import json
import re
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from google.genai.errors import APIError
from fastapi.testclient import TestClient
from openai import OpenAI
from pydantic import SecretStr

from app.agents import academic as academic_agent_module
from app.agents import multilingual as multilingual_agent_module
from app.api.routes import academic as academic_routes
from app.api.schemas.academic import GeneratedQuizQuestion, GeneratedQuizResponse
from app.api.schemas.multilingual import DetectedLanguage, SupportedLanguage
from app.core.database import Base, SessionLocal, engine
from app.core.config import get_settings
from app.core.security import hash_password
from app.main import app
from app.models.academic import (
    AcademicQuizAnswer,
    AcademicQuizAttempt,
    StudyMaterial,
)
from app.models.user import Admin, Faculty
from app.repositories.academic_vectors import AcademicVectorStore
from app.services import academic_ai as academic_ai_service
from app.services.academic_ai import (
    AcademicAIConfigurationError,
    GeminiAcademicAIProvider,
    OpenAIAcademicAIProvider,
)
from app.services.academic_documents import chunk_pdf_pages


class StubAcademicAIProvider:
    embedding_model = "test-embedding-model"

    def __init__(self) -> None:
        self.last_question_contexts: list[tuple[str, int, str]] = []
        self.last_simple_english = False
        self.last_question = ""
        self.translation_calls: list[tuple[str, SupportedLanguage, SupportedLanguage]] = []

    def embed_texts(
        self,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
    ) -> list[list[float]]:
        del task_type
        return [
            [
                float(len(text) % 7 + 1),
                float(len(text) % 5 + 1),
                1.0,
            ]
            for text in texts
        ]

    def answer_question(
        self,
        question: str,
        contexts: list[tuple[str, int, str]],
        simple_english: bool,
    ) -> str:
        self.last_question = question
        self.last_question_contexts = contexts
        self.last_simple_english = simple_english
        return "Generated answer based on retrieved study material."

    def generate_quiz(
        self,
        context: str,
        question_count: int,
        simple_english: bool,
    ) -> GeneratedQuizResponse:
        self.last_simple_english = simple_english
        questions = [
            GeneratedQuizQuestion(
                question=f"Question {index + 1} based on the material?",
                options=["First", "Second", "Third", "Fourth"],
                correct_option=index % 4,
                explanation=f"Explanation from the study material for question {index + 1}.",
            )
            for index in range(question_count)
        ]
        return GeneratedQuizResponse(questions=questions)

    def detect_language(self, text: str) -> DetectedLanguage:
        if any("\u0c80" <= character <= "\u0cff" for character in text):
            return DetectedLanguage.KANNADA
        if any("\u0900" <= character <= "\u097f" for character in text):
            return DetectedLanguage.HINDI
        if any(ord(character) > 127 for character in text):
            return DetectedLanguage.OTHER
        return DetectedLanguage.ENGLISH

    def translate_text(
        self,
        text: str,
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> str:
        self.translation_calls.append((text, source_language, target_language))
        if source_language == target_language:
            return text
        return f"<{source_language.value}-to-{target_language.value}>{text}"


class MockGeminiModels:
    def __init__(self) -> None:
        self.embedding_calls: list[dict[str, Any]] = []
        self.generation_calls: list[dict[str, Any]] = []

    def embed_content(self, **kwargs: Any) -> Any:
        self.embedding_calls.append(kwargs)
        return SimpleNamespace(
            embeddings=[
                SimpleNamespace(values=[1.0] * 768)
                for _ in kwargs["contents"]
            ]
        )

    def generate_content(self, **kwargs: Any) -> Any:
        self.generation_calls.append(kwargs)
        system_prompt = kwargs["config"].system_instruction
        if "Identify the primary language" in system_prompt:
            language = "hi" if any("\u0900" <= char <= "\u097f" for char in kwargs["contents"]) else "en"
            content = json.dumps({"language": language})
        elif "Translate the supplied text from Hindi to English" in system_prompt:
            content = "What does photosynthesis do?"
        elif "Translate the supplied text from English to Kannada" in system_prompt:
            content = "ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ ಬೆಳಕನ್ನು ರಾಸಾಯನಿಕ ಶಕ್ತಿಯಾಗಿ ಪರಿವರ್ತಿಸುತ್ತದೆ."
        elif "Create multiple-choice questions" in system_prompt:
            content = (
                '{"questions":[{"question":"What does photosynthesis convert?",'
                '"options":["Light energy","Sound","Water only","Air"],'
                '"correct_option":0,"explanation":"The material describes energy conversion."}]}'
            )
        elif "Create a structured lesson plan" in system_prompt:
            content = (
                '{"topic":"Photosynthesis","learning_objectives":["Explain light conversion."],'
                '"sections":[{"title":"Energy conversion",'
                '"explanation":"Light energy becomes chemical energy.",'
                '"key_points":["Chlorophyll absorbs sunlight."]}],'
                '"recap":"Photosynthesis stores light energy."}'
            )
        elif "You are an academic assistant." in system_prompt:
            content = "Photosynthesis converts light energy into chemical energy."
        elif "Translate the supplied text" in system_prompt:
            content = "ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ ಬೆಳಕನ್ನು ರಾಸಾಯನಿಕ ಶಕ್ತಿಯಾಗಿ ಪರಿವರ್ತಿಸುತ್ತದೆ."
        else:
            raise AssertionError(f"Unexpected Gemini system prompt: {system_prompt}")
        return SimpleNamespace(text=content)


class MockGeminiClient:
    def __init__(self, models: MockGeminiModels | None = None) -> None:
        self.models = models or MockGeminiModels()


@pytest.fixture
def client() -> Iterator[TestClient]:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as test_client:
        yield test_client
    Base.metadata.drop_all(bind=engine)


@pytest.fixture
def accounts(client: TestClient) -> dict[str, dict[str, int | str]]:
    student_ids: dict[str, int] = {}
    for label, email in (
        ("Student One", "academic.student.one@example.com"),
        ("Student Two", "academic.student.two@example.com"),
    ):
        response = client.post(
            "/api/auth/register",
            json={
                "name": label,
                "email": email,
                "password": "student-password-123",
            },
        )
        assert response.status_code == 201
        student_ids[email] = response.json()["id"]

    account_data = {
        "faculty": ("Faculty One", "academic.faculty@example.com", Faculty),
        "admin": ("Admin One", "academic.admin@example.com", Admin),
    }
    accounts_by_role: dict[str, dict[str, int | str]] = {
        "student": {
            "id": student_ids["academic.student.one@example.com"],
            "email": "academic.student.one@example.com",
            "password": "student-password-123",
        },
        "student_two": {
            "id": student_ids["academic.student.two@example.com"],
            "email": "academic.student.two@example.com",
            "password": "student-password-123",
        },
    }
    for role, (name, email, model) in account_data.items():
        with SessionLocal() as db:
            user = model(
                name=name,
                email=email,
                password_hash=hash_password("staff-password-123"),
            )
            db.add(user)
            db.commit()
            db.refresh(user)
            accounts_by_role[role] = {
                "id": user.id,
                "email": email,
                "password": "staff-password-123",
            }

    for account in accounts_by_role.values():
        login = client.post(
            "/api/auth/login",
            json={"email": account["email"], "password": account["password"]},
        )
        assert login.status_code == 200
        account["token"] = login.json()["access_token"]
    return accounts_by_role


@pytest.fixture
def academic_ai(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> StubAcademicAIProvider:
    provider = StubAcademicAIProvider()
    vector_store = AcademicVectorStore(tmp_path / "chroma", provider.embedding_model)
    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_ai_provider",
        lambda: provider,
    )
    monkeypatch.setattr(
        multilingual_agent_module,
        "get_academic_ai_provider",
        lambda: provider,
    )
    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_vector_store",
        lambda _embedding_model: vector_store,
    )
    return provider


def _authorization(accounts: dict[str, dict[str, int | str]], role: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {accounts[role]['token']}"}


def _create_pdf(text: str) -> bytes:
    escaped_text = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 40 250 Td ({escaped_text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
        ),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Length " + str(len(stream)).encode("ascii") + b" >>\nstream\n"
        + stream
        + b"\nendstream",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_number} 0 obj\n".encode("ascii"))
        pdf.extend(body)
        pdf.extend(b"\nendobj\n")
    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(pdf)


def _upload_pdf(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    role: str = "faculty",
) -> Any:
    return client.post(
        "/api/academic/materials",
        headers=_authorization(accounts, role),
        files={
            "file": (
                "biology-notes.pdf",
                _create_pdf(
                    "Photosynthesis converts light energy into chemical energy. "
                    "Chlorophyll absorbs sunlight in the leaves."
                ),
                "application/pdf",
            )
        },
    )


def test_faculty_and_admin_can_upload_pdf_and_index_chunks(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    student_upload = _upload_pdf(client, accounts, "student")
    faculty_upload = _upload_pdf(client, accounts)
    admin_upload = _upload_pdf(client, accounts, "admin")

    assert student_upload.status_code == 403
    assert faculty_upload.status_code == 201
    assert admin_upload.status_code == 201
    material = faculty_upload.json()
    assert material["filename"] == "biology-notes.pdf"
    assert material["page_count"] == 1
    assert material["chunk_count"] == 1
    assert material["uploader_id"] == accounts["faculty"]["id"]

    with SessionLocal() as db:
        stored_material = db.get(StudyMaterial, material["id"])
        assert stored_material is not None
        assert stored_material.embedding_model == academic_ai.embedding_model

    materials = client.get("/api/academic/materials", headers=_authorization(accounts, "student"))
    assert materials.status_code == 200
    assert {item["id"] for item in materials.json()} == {
        faculty_upload.json()["id"],
        admin_upload.json()["id"],
    }


def test_pdf_validation_rejects_invalid_files_and_oversized_uploads(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = _authorization(accounts, "faculty")
    wrong_extension = client.post(
        "/api/academic/materials",
        headers=headers,
        files={"file": ("notes.txt", b"%PDF-1.4", "application/pdf")},
    )
    wrong_media_type = client.post(
        "/api/academic/materials",
        headers=headers,
        files={"file": ("notes.pdf", b"%PDF-1.4", "text/plain")},
    )
    invalid_signature = client.post(
        "/api/academic/materials",
        headers=headers,
        files={"file": ("notes.pdf", b"not a pdf", "application/pdf")},
    )

    assert wrong_extension.status_code == 415
    assert wrong_media_type.status_code == 415
    assert invalid_signature.status_code == 422

    monkeypatch.setattr(
        academic_routes,
        "get_settings",
        lambda: type("Limits", (), {"academic_max_pdf_bytes": 8})(),
    )
    oversized = client.post(
        "/api/academic/materials",
        headers=headers,
        files={"file": ("large.pdf", b"%PDF-1.4 larger than limit", "application/pdf")},
    )
    assert oversized.status_code == 413


def test_pdf_chunking_respects_size_and_overlap() -> None:
    text = "A meaningful sentence follows. " * 60
    chunks = chunk_pdf_pages([(4, text)], chunk_size=300, overlap=40)

    assert len(chunks) > 1
    assert all(len(chunk.text) <= 300 for chunk in chunks)
    assert all(chunk.page_number == 4 for chunk in chunks)
    assert [chunk.index for chunk in chunks] == list(range(len(chunks)))
    assert re.search(r"sentence|meaningful", chunks[0].text, re.IGNORECASE)


def test_question_answers_use_retrieved_material_and_return_page_sources(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    upload = _upload_pdf(client, accounts)
    assert upload.status_code == 201
    material_id = upload.json()["id"]

    answer = client.post(
        "/api/academic/questions",
        headers=_authorization(accounts, "student"),
        json={
            "question": "What does photosynthesis do?",
            "material_ids": [material_id],
            "simple_english": True,
        },
    )
    faculty_question = client.post(
        "/api/academic/questions",
        headers=_authorization(accounts, "faculty"),
        json={"question": "What does photosynthesis do?"},
    )

    assert answer.status_code == 200
    assert answer.json()["answer"] == "Generated answer based on retrieved study material."
    assert answer.json()["sources"] == [
        {
            "material_id": material_id,
            "filename": "biology-notes.pdf",
            "page_number": 1,
            "chunk_index": 0,
        }
    ]
    assert academic_ai.last_simple_english is True
    assert academic_ai.last_question_contexts[0][0:2] == ("biology-notes.pdf", 1)
    assert faculty_question.status_code == 403


def test_multilingual_question_uses_preference_and_preserves_sources(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    upload = _upload_pdf(client, accounts)
    material_id = upload.json()["id"]
    headers = _authorization(accounts, "student")
    preference = client.put(
        "/api/multilingual/preference",
        headers=headers,
        json={"preferred_language": "hi"},
    )

    answer = client.post(
        "/api/academic/questions",
        headers=headers,
        json={
            "question": "ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ ಎಂದರೇನು?",
            "material_ids": [material_id],
        },
    )

    assert preference.status_code == 200
    assert answer.status_code == 200
    assert answer.json()["detected_language"] == "kn"
    assert answer.json()["response_language"] == "hi"
    assert answer.json()["answer"].startswith("<en-to-hi>")
    assert answer.json()["sources"][0]["material_id"] == material_id
    assert academic_ai.last_question.startswith("<kn-to-en>")
    assert academic_ai.last_question_contexts[0][0:2] == ("biology-notes.pdf", 1)


def test_multilingual_endpoints_detect_translate_and_reject_unsupported_language(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    headers = _authorization(accounts, "student")
    detected = client.post(
        "/api/multilingual/detect",
        headers=headers,
        json={"text": "ನಮಸ್ಕಾರ"},
    )
    translated = client.post(
        "/api/multilingual/translate",
        headers=headers,
        json={"text": "ನಮಸ್ಕಾರ", "target_language": "hi"},
    )
    unsupported_detection = client.post(
        "/api/multilingual/detect",
        headers=headers,
        json={"text": "こんにちは"},
    )
    unsupported_translation = client.post(
        "/api/multilingual/translate",
        headers=headers,
        json={"text": "こんにちは", "target_language": "en"},
    )
    unsupported_question = client.post(
        "/api/academic/questions",
        headers=headers,
        json={"question": "こんにちは"},
    )
    hindi_detection = client.post(
        "/api/multilingual/detect",
        headers=headers,
        json={"text": "यह हिंदी में लिखा गया वाक्य है।"},
    )
    unauthenticated = client.post(
        "/api/multilingual/detect",
        json={"text": "hello"},
    )

    assert detected.status_code == 200
    assert detected.json()["supported_language"] == "kn"
    assert translated.status_code == 200
    assert translated.json()["source_language"] == "kn"
    assert translated.json()["target_language"] == "hi"
    assert translated.json()["translated_text"] == "<kn-to-hi>ನಮಸ್ಕಾರ"
    assert unsupported_detection.status_code == 200
    assert unsupported_detection.json()["supported"] is False
    assert unsupported_detection.json()["detected_language"] == "other"
    assert unsupported_translation.status_code == 422
    assert unsupported_question.status_code == 422
    assert hindi_detection.status_code == 200
    assert hindi_detection.json()["supported_language"] == "hi"
    assert unauthenticated.status_code == 401
    assert len(academic_ai.translation_calls) == 1


def test_language_preference_is_student_only_and_defaults_to_english(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
) -> None:
    default = client.get(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "student"),
    )
    faculty_access = client.get(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "faculty"),
    )
    invalid_preference = client.put(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "student"),
        json={"preferred_language": "ta"},
    )
    updated = client.put(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "student"),
        json={"preferred_language": "kn"},
    )
    persisted = client.get(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "student"),
    )

    assert default.status_code == 200
    assert default.json()["preferred_language"] == "en"
    assert faculty_access.status_code == 403
    assert invalid_preference.status_code == 422
    assert updated.status_code == 200
    assert persisted.json()["preferred_language"] == "kn"


def test_missing_ai_configuration_returns_service_unavailable(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable_provider() -> None:
        raise AcademicAIConfigurationError(
            "Academic AI is not configured. Set OPENAI_API_KEY in backend/.env."
        )

    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_ai_provider",
        unavailable_provider,
    )
    monkeypatch.setattr(
        multilingual_agent_module,
        "get_academic_ai_provider",
        unavailable_provider,
    )
    upload = _upload_pdf(client, accounts)
    question = client.post(
        "/api/academic/questions",
        headers=_authorization(accounts, "student"),
        json={"question": "Explain a topic in the study materials."},
    )
    translate = client.post(
        "/api/multilingual/translate",
        headers=_authorization(accounts, "student"),
        json={"text": "hello", "target_language": "kn"},
    )

    assert upload.status_code == 503
    assert question.status_code == 503
    assert translate.status_code == 503
    assert "OPENAI_API_KEY" in upload.json()["detail"]
    with SessionLocal() as db:
        assert db.query(StudyMaterial).count() == 0


def test_openai_provider_requires_a_configured_api_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = get_settings().model_copy(
        update={"academic_ai_provider": "openai", "openai_api_key": None}
    )
    factory = academic_ai_service.get_academic_ai_provider
    factory.cache_clear()
    monkeypatch.setattr(academic_ai_service, "get_settings", lambda: settings)

    with pytest.raises(AcademicAIConfigurationError, match="OPENAI_API_KEY"):
        factory()

    factory.cache_clear()


def test_openai_adapter_maps_embeddings_answers_and_quiz_json() -> None:
    quiz_json = (
        '{"questions":[{"question":"Which process uses light?",'
        '"options":["A","B","C","D"],"correct_option":0,'
        '"explanation":"The material describes photosynthesis."}]}'
    )
    lesson_json = (
        '{"topic":"Photosynthesis","learning_objectives":["Explain light conversion."],'
        '"sections":[{"title":"Energy conversion",'
        '"explanation":"Light energy becomes chemical energy.",'
        '"key_points":["Chlorophyll absorbs sunlight."]}],'
        '"recap":"Photosynthesis stores light energy."}'
    )

    def handle_openai(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/embeddings"):
            request_payload = json.loads(request.content)
            data = [
                {
                    "object": "embedding",
                    "index": index,
                    "embedding": [float(index + 1), 0.5],
                }
                for index in reversed(range(len(request_payload["input"])))
            ]
            return httpx.Response(
                200,
                json={
                    "object": "list",
                    "data": data,
                    "model": "test-embedding-model",
                    "usage": {"prompt_tokens": 1, "total_tokens": 1},
                },
            )

        request_payload = json.loads(request.content)
        if request_payload.get("response_format") == {"type": "json_object"}:
            system_prompt = request_payload["messages"][0]["content"]
            if "Identify the primary language" in system_prompt:
                content = '{"language":"kn"}'
            elif "Create a structured lesson plan" in system_prompt:
                content = lesson_json
            elif "Translate every string" in system_prompt:
                content = '{"translations":["ಪ್ರಥಮ","ದ್ವಿತೀಯ"]}'
            else:
                content = quiz_json
        elif "Translate the supplied text" in request_payload["messages"][0]["content"]:
            content = "Translated academic answer [notes.pdf, p. 1]."
        else:
            content = "Photosynthesis converts light into chemical energy [notes.pdf, p. 1]."
        return httpx.Response(
            200,
            json={
                "id": "chatcmpl-test",
                "object": "chat.completion",
                "created": 1,
                "model": "test-chat-model",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": content},
                    }
                ],
                "usage": {
                    "prompt_tokens": 1,
                    "completion_tokens": 1,
                    "total_tokens": 2,
                },
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handle_openai))
    openai_client = OpenAI(
        api_key="unit-test-key",
        base_url="https://test.openai.invalid/v1",
        http_client=http_client,
    )
    provider = OpenAIAcademicAIProvider(
        client=openai_client,
        embedding_model="test-embedding-model",
        chat_model="test-chat-model",
    )

    embeddings = provider.embed_texts(["first", "second"])
    answer = provider.answer_question(
        "What does photosynthesis do?",
        [("notes.pdf", 1, "Photosynthesis converts light into chemical energy.")],
        simple_english=True,
    )
    quiz = provider.generate_quiz(
        "Photosynthesis converts light into chemical energy.",
        question_count=1,
        simple_english=True,
    )
    detected = provider.detect_language("ನಮಸ್ಕಾರ")
    translated = provider.translate_text(
        "ನಮಸ್ಕಾರ",
        SupportedLanguage.KANNADA,
        SupportedLanguage.HINDI,
    )
    lesson = provider.generate_lesson_plan(
        "Photosynthesis",
        "Chlorophyll absorbs sunlight.",
        simple_english=True,
    )
    translated_fields = provider.translate_texts(
        ["First", "Second"],
        SupportedLanguage.ENGLISH,
        SupportedLanguage.KANNADA,
    )

    assert embeddings == [[1.0, 0.5], [2.0, 0.5]]
    assert "chemical energy" in answer
    assert quiz.questions[0].correct_option == 0
    assert detected == DetectedLanguage.KANNADA
    assert translated == "Translated academic answer [notes.pdf, p. 1]."
    assert lesson.sections[0].title == "Energy conversion"
    assert translated_fields == ["ಪ್ರಥಮ", "ದ್ವಿತೀಯ"]
    http_client.close()


def test_gemini_adapter_uses_matching_retrieval_dimensions_and_shared_generation() -> None:
    models = MockGeminiModels()
    provider = GeminiAcademicAIProvider(
        client=MockGeminiClient(models),
        embedding_model="gemini-embedding-001",
        chat_model="gemini-3.8-flash",
    )

    document_embedding = provider.embed_texts(
        ["Photosynthesis converts light energy."],
        task_type="RETRIEVAL_DOCUMENT",
    )[0]
    query_embedding = provider.embed_texts(
        ["What does photosynthesis do?"],
        task_type="RETRIEVAL_QUERY",
    )[0]
    answer = provider.answer_question(
        "What does photosynthesis do?",
        [("biology.pdf", 1, "Photosynthesis converts light energy into chemical energy.")],
        simple_english=True,
    )
    quiz = provider.generate_quiz(
        "Photosynthesis converts light energy.",
        question_count=1,
        simple_english=True,
    )
    lesson = provider.generate_lesson_plan(
        "Photosynthesis",
        "Chlorophyll absorbs sunlight.",
        simple_english=True,
    )
    translated = provider.translate_text(
        "Photosynthesis stores light energy.",
        SupportedLanguage.ENGLISH,
        SupportedLanguage.KANNADA,
    )

    assert len(document_embedding) == len(query_embedding) == 768
    assert sum(value * value for value in document_embedding) == pytest.approx(1.0)
    assert sum(value * value for value in query_embedding) == pytest.approx(1.0)
    assert [
        call["config"].task_type for call in models.embedding_calls
    ] == ["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"]
    assert all(call["config"].output_dimensionality == 768 for call in models.embedding_calls)
    assert "chemical energy" in answer
    assert quiz.questions[0].correct_option == 0
    assert lesson.sections[0].title == "Energy conversion"
    assert translated.startswith("ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ")
    assert all(call["model"] == "gemini-3.8-flash" for call in models.generation_calls)


def test_gemini_provider_requires_key_and_is_selected_by_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory = academic_ai_service.get_academic_ai_provider
    mock_client = MockGeminiClient()
    settings = get_settings().model_copy(
        update={
            "academic_ai_provider": "gemini",
            "gemini_api_key": None,
        }
    )
    monkeypatch.setattr(academic_ai_service, "get_settings", lambda: settings)
    factory.cache_clear()

    with pytest.raises(AcademicAIConfigurationError, match="GEMINI_API_KEY"):
        factory()

    settings = settings.model_copy(update={"gemini_api_key": SecretStr("unit-test-key")})
    monkeypatch.setattr(academic_ai_service, "get_settings", lambda: settings)
    monkeypatch.setattr(
        academic_ai_service.genai,
        "Client",
        lambda api_key: mock_client,
    )
    factory.cache_clear()
    provider = factory()

    assert isinstance(provider, GeminiAcademicAIProvider)
    assert provider.embedding_model == "gemini-embedding-001"
    factory.cache_clear()


def test_gemini_pdf_question_translation_and_quiz_use_mocked_sdk(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    models = MockGeminiModels()
    provider = GeminiAcademicAIProvider(
        client=MockGeminiClient(models),
        embedding_model="gemini-embedding-001",
        chat_model="gemini-3.8-flash",
    )
    vector_store = AcademicVectorStore(tmp_path / "gemini-chroma", provider.embedding_model)
    monkeypatch.setattr(academic_agent_module, "get_academic_ai_provider", lambda: provider)
    monkeypatch.setattr(
        multilingual_agent_module,
        "get_academic_ai_provider",
        lambda: provider,
    )
    monkeypatch.setattr(
        academic_agent_module,
        "get_academic_vector_store",
        lambda _embedding_model: vector_store,
    )

    uploaded = _upload_pdf(client, accounts)
    assert uploaded.status_code == 201
    material_id = uploaded.json()["id"]
    assert models.embedding_calls[0]["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert models.embedding_calls[0]["config"].output_dimensionality == 768

    preference = client.put(
        "/api/multilingual/preference",
        headers=_authorization(accounts, "student"),
        json={"preferred_language": "kn"},
    )
    answer = client.post(
        "/api/academic/questions",
        headers=_authorization(accounts, "student"),
        json={
            "question": "प्रकाश संश्लेषण क्या है?",
            "material_ids": [material_id],
        },
    )
    translated = client.post(
        "/api/multilingual/translate",
        headers=_authorization(accounts, "student"),
        json={"text": "Photosynthesis stores light energy.", "target_language": "kn"},
    )
    quiz = client.post(
        "/api/academic/quizzes",
        headers=_authorization(accounts, "student"),
        json={"material_id": material_id, "question_count": 1},
    )

    assert preference.status_code == 200
    assert answer.status_code == 200
    assert answer.json()["detected_language"] == "hi"
    assert answer.json()["response_language"] == "kn"
    assert answer.json()["sources"][0]["material_id"] == material_id
    assert answer.json()["answer"].startswith("ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ")
    assert translated.status_code == 200
    assert translated.json()["translated_text"].startswith("ದ್ಯುತಿಸಂಶ್ಲೇಷಣೆ")
    assert quiz.status_code == 201
    assert len(quiz.json()["questions"]) == 1
    assert any(
        call["config"].task_type == "RETRIEVAL_QUERY"
        for call in models.embedding_calls
    )
    assert any(
        call["config"].response_mime_type == "application/json"
        for call in models.generation_calls
    )


def test_gemini_rate_limits_are_reported_as_http_429(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class RateLimitedModels(MockGeminiModels):
        def embed_content(self, **kwargs: Any) -> Any:
            raise APIError(429, {"message": "RESOURCE_EXHAUSTED"})

    provider = GeminiAcademicAIProvider(
        client=MockGeminiClient(RateLimitedModels()),
        embedding_model="gemini-embedding-001",
        chat_model="gemini-3.8-flash",
    )
    monkeypatch.setattr(academic_agent_module, "get_academic_ai_provider", lambda: provider)

    response = _upload_pdf(client, accounts)

    assert response.status_code == 429
    assert "rate limit or quota exceeded" in response.json()["detail"]


def test_quiz_creation_hides_answer_key_and_submission_persists_score(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    upload = _upload_pdf(client, accounts)
    material_id = upload.json()["id"]
    quiz_response = client.post(
        "/api/academic/quizzes",
        headers=_authorization(accounts, "student"),
        json={"material_id": material_id, "question_count": 2, "simple_english": True},
    )
    assert quiz_response.status_code == 201
    quiz = quiz_response.json()
    assert len(quiz["questions"]) == 2
    assert all("correct_option" not in question for question in quiz["questions"])
    assert all("explanation" not in question for question in quiz["questions"])
    assert academic_ai.last_simple_english is True

    other_student_access = client.get(
        f"/api/academic/quizzes/{quiz['id']}",
        headers=_authorization(accounts, "student_two"),
    )
    faculty_generation = client.post(
        "/api/academic/quizzes",
        headers=_authorization(accounts, "faculty"),
        json={"material_id": material_id, "question_count": 2},
    )
    assert other_student_access.status_code == 404
    assert faculty_generation.status_code == 403

    submission = client.post(
        f"/api/academic/quizzes/{quiz['id']}/submit",
        headers=_authorization(accounts, "student"),
        json={
            "answers": [
                {"question_id": quiz["questions"][0]["id"], "selected_option": 0},
                {"question_id": quiz["questions"][1]["id"], "selected_option": 0},
            ]
        },
    )
    assert submission.status_code == 201
    result = submission.json()
    assert result["score"] == 1
    assert result["total_questions"] == 2
    assert result["percentage"] == 50
    assert result["answers"][0]["is_correct"] is True
    assert result["answers"][1]["is_correct"] is False

    with SessionLocal() as db:
        attempt = db.get(AcademicQuizAttempt, result["attempt_id"])
        assert attempt is not None
        assert attempt.score == 1
        assert db.query(AcademicQuizAnswer).filter_by(attempt_id=attempt.id).count() == 2


def test_quiz_rejects_question_ids_not_in_quiz(
    client: TestClient,
    accounts: dict[str, dict[str, int | str]],
    academic_ai: StubAcademicAIProvider,
) -> None:
    material = _upload_pdf(client, accounts).json()
    quiz = client.post(
        "/api/academic/quizzes",
        headers=_authorization(accounts, "student"),
        json={"material_id": material["id"], "question_count": 1},
    ).json()

    response = client.post(
        f"/api/academic/quizzes/{quiz['id']}/submit",
        headers=_authorization(accounts, "student"),
        json={"answers": [{"question_id": 999999, "selected_option": 0}]},
    )

    assert response.status_code == 422
