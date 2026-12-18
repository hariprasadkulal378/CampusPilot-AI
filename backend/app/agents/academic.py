import math
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.schemas.academic import (
    AcademicAnswerResponse,
    AcademicQuestionRequest,
    GeneratedLessonPlan,
    GeneratedQuizResponse,
    QuizAnswerResult,
    QuizAttemptResponse,
    QuizGenerationRequest,
    QuizQuestionResponse,
    QuizResponse,
    QuizSubmissionRequest,
    SourceReference,
    StudyMaterialResponse,
)
from app.core.config import get_settings
from app.models.academic import (
    AcademicQuiz,
    AcademicQuizAnswer,
    AcademicQuizAttempt as QuizAttempt,
    AcademicQuizQuestion,
    StudyMaterial,
)
from app.repositories.academic_vectors import RetrievedChunk, get_academic_vector_store
from app.services.academic_ai import (
    AcademicAIProviderError,
    get_academic_ai_provider,
)
from app.services.academic_documents import chunk_pdf_pages, extract_pdf_pages


class StudyMaterialNotFound(Exception):
    pass


class NoRelevantStudyMaterial(Exception):
    pass


class EmbeddingModelMismatch(Exception):
    pass


class QuizNotFound(Exception):
    pass


class InvalidQuizSubmission(Exception):
    pass


class AcademicAssistanceAgent:
    def upload_material(
        self,
        db: Session,
        filename: str,
        content: bytes,
        uploader_id: int,
    ) -> StudyMaterial:
        settings = get_settings()
        pages = extract_pdf_pages(content, settings.academic_max_pdf_pages)
        chunks = chunk_pdf_pages(
            pages,
            settings.academic_chunk_size,
            settings.academic_chunk_overlap,
        )
        provider = get_academic_ai_provider()
        embeddings = provider.embed_texts(
            [chunk.text for chunk in chunks],
            task_type="RETRIEVAL_DOCUMENT",
        )
        self._validate_embeddings(embeddings, len(chunks))

        material_id = str(uuid4())
        vector_store = get_academic_vector_store(provider.embedding_model)
        vector_chunks = [
            (chunk.index, chunk.page_number, chunk.text)
            for chunk in chunks
        ]
        vector_store.add_material(
            material_id,
            filename,
            vector_chunks,
            embeddings,
        )
        material = StudyMaterial(
            id=material_id,
            filename=filename,
            uploader_id=uploader_id,
            page_count=len(pages),
            chunk_count=len(chunks),
            embedding_model=provider.embedding_model,
            created_at=datetime.now(UTC),
        )
        db.add(material)
        try:
            db.commit()
        except SQLAlchemyError:
            db.rollback()
            vector_store.delete_material(material_id)
            raise
        db.refresh(material)
        return material

    def list_materials(self, db: Session) -> list[StudyMaterialResponse]:
        materials = db.scalars(
            select(StudyMaterial).order_by(StudyMaterial.created_at.desc())
        )
        return [StudyMaterialResponse.model_validate(material) for material in materials]

    def answer_question(
        self,
        db: Session,
        request: AcademicQuestionRequest,
    ) -> AcademicAnswerResponse:
        settings = get_settings()
        provider = get_academic_ai_provider()
        materials = self._get_requested_materials(db, request.material_ids)
        if not materials:
            raise NoRelevantStudyMaterial
        if any(material.embedding_model != provider.embedding_model for material in materials):
            raise EmbeddingModelMismatch

        query_embeddings = provider.embed_texts(
            [request.question],
            task_type="RETRIEVAL_QUERY",
        )
        self._validate_embeddings(query_embeddings, 1)
        vector_store = get_academic_vector_store(provider.embedding_model)
        material_ids = [material.id for material in materials]
        retrieved = vector_store.search(
            query_embeddings[0],
            settings.academic_top_k,
            material_ids,
        )
        relevant_chunks = [
            chunk
            for chunk in retrieved
            if chunk.distance is None or chunk.distance <= settings.academic_max_cosine_distance
        ]
        if not relevant_chunks:
            raise NoRelevantStudyMaterial

        contexts = [
            (chunk.filename, chunk.page_number, chunk.text)
            for chunk in relevant_chunks
        ]
        answer = provider.answer_question(
            request.question,
            contexts,
            request.simple_english,
        )
        sources = self._source_references(relevant_chunks)
        return AcademicAnswerResponse(answer=answer, sources=sources)

    def create_lesson_plan(
        self,
        db: Session,
        topic: str,
        material_ids: list[str],
        simple_english: bool,
    ) -> tuple[GeneratedLessonPlan, list[SourceReference]]:
        settings = get_settings()
        materials = self._get_requested_materials(db, material_ids)
        if not materials:
            raise NoRelevantStudyMaterial
        provider = get_academic_ai_provider()
        if any(material.embedding_model != provider.embedding_model for material in materials):
            raise EmbeddingModelMismatch

        query_embeddings = provider.embed_texts(
            [topic],
            task_type="RETRIEVAL_QUERY",
        )
        self._validate_embeddings(query_embeddings, 1)
        vector_store = get_academic_vector_store(provider.embedding_model)
        retrieved = vector_store.search(
            query_embeddings[0],
            settings.academic_top_k,
            [material.id for material in materials],
        )
        relevant_chunks = [
            chunk
            for chunk in retrieved
            if chunk.distance is None or chunk.distance <= settings.academic_max_cosine_distance
        ]
        if not relevant_chunks:
            raise NoRelevantStudyMaterial

        lesson = provider.generate_lesson_plan(
            topic,
            self._format_quiz_context(relevant_chunks),
            simple_english,
        )
        return lesson, self._source_references(relevant_chunks)

    def create_quiz_questions(
        self,
        db: Session,
        material_ids: list[str],
        question_count: int,
        simple_english: bool,
    ) -> GeneratedQuizResponse:
        settings = get_settings()
        materials = self._get_requested_materials(db, material_ids)
        if not materials:
            raise NoRelevantStudyMaterial
        provider = get_academic_ai_provider()
        if any(material.embedding_model != provider.embedding_model for material in materials):
            raise EmbeddingModelMismatch

        vector_store = get_academic_vector_store(provider.embedding_model)
        chunks = [
            chunk
            for material in materials
            for chunk in vector_store.get_material_chunks(
                material.id,
                settings.academic_quiz_context_chunks,
            )
        ]
        if not chunks:
            raise NoRelevantStudyMaterial
        generated = provider.generate_quiz(
            self._format_quiz_context(chunks),
            question_count,
            simple_english,
        )
        if len(generated.questions) != question_count:
            raise AcademicAIProviderError(
                "The AI provider returned a different number of questions than requested"
            )
        return generated

    def create_quiz(
        self,
        db: Session,
        student_id: int,
        request: QuizGenerationRequest,
    ) -> QuizResponse:
        material = db.get(StudyMaterial, request.material_id)
        if material is None:
            raise StudyMaterialNotFound

        provider = get_academic_ai_provider()
        if material.embedding_model != provider.embedding_model:
            raise EmbeddingModelMismatch
        settings = get_settings()
        vector_store = get_academic_vector_store(provider.embedding_model)
        chunks = vector_store.get_material_chunks(
            material.id,
            settings.academic_quiz_context_chunks,
        )
        if not chunks:
            raise NoRelevantStudyMaterial
        context = self._format_quiz_context(chunks)
        generated = provider.generate_quiz(
            context,
            request.question_count,
            request.simple_english,
        )
        if len(generated.questions) != request.question_count:
            raise AcademicAIProviderError(
                "The AI provider returned a different number of questions than requested"
            )

        quiz = AcademicQuiz(
            material_id=material.id,
            student_id=student_id,
            simple_english=request.simple_english,
            created_at=datetime.now(UTC),
        )
        db.add(quiz)
        db.flush()
        questions = [
            AcademicQuizQuestion(
                quiz_id=quiz.id,
                position=position,
                question=question.question,
                options=question.options,
                correct_option=question.correct_option,
                explanation=question.explanation,
            )
            for position, question in enumerate(generated.questions, start=1)
        ]
        db.add_all(questions)
        db.commit()
        db.refresh(quiz)
        return self._build_quiz_response(quiz, material.filename, questions)

    def get_quiz(
        self,
        db: Session,
        quiz_id: int,
        student_id: int,
    ) -> QuizResponse:
        quiz = db.scalar(
            select(AcademicQuiz).where(
                AcademicQuiz.id == quiz_id,
                AcademicQuiz.student_id == student_id,
            )
        )
        if quiz is None:
            raise QuizNotFound
        material = db.get(StudyMaterial, quiz.material_id)
        if material is None:
            raise StudyMaterialNotFound
        questions = list(
            db.scalars(
                select(AcademicQuizQuestion)
                .where(AcademicQuizQuestion.quiz_id == quiz.id)
                .order_by(AcademicQuizQuestion.position)
            )
        )
        return self._build_quiz_response(quiz, material.filename, questions)

    def submit_quiz(
        self,
        db: Session,
        quiz_id: int,
        student_id: int,
        request: QuizSubmissionRequest,
    ) -> QuizAttemptResponse:
        quiz = db.scalar(
            select(AcademicQuiz).where(
                AcademicQuiz.id == quiz_id,
                AcademicQuiz.student_id == student_id,
            )
        )
        if quiz is None:
            raise QuizNotFound
        questions = list(
            db.scalars(
                select(AcademicQuizQuestion)
                .where(AcademicQuizQuestion.quiz_id == quiz.id)
                .order_by(AcademicQuizQuestion.position)
            )
        )
        question_ids = {question.id for question in questions}
        submitted_answers = {
            answer.question_id: answer.selected_option for answer in request.answers
        }
        if not set(submitted_answers).issubset(question_ids):
            raise InvalidQuizSubmission

        result_items: list[QuizAnswerResult] = []
        answer_records: list[tuple[int, int | None, bool]] = []
        for question in questions:
            selected_option = submitted_answers.get(question.id)
            is_correct = selected_option == question.correct_option
            result_items.append(
                QuizAnswerResult(
                    question_id=question.id,
                    selected_option=selected_option,
                    correct_option=question.correct_option,
                    is_correct=is_correct,
                    explanation=question.explanation,
                )
            )
            answer_records.append((question.id, selected_option, is_correct))

        total_questions = len(questions)
        score = sum(result.is_correct for result in result_items)
        percentage = round(score * 100 / total_questions, 2) if total_questions else 0.0
        attempt = QuizAttempt(
            quiz_id=quiz.id,
            student_id=student_id,
            score=score,
            total_questions=total_questions,
            percentage=percentage,
            submitted_at=datetime.now(UTC),
        )
        db.add(attempt)
        db.flush()
        db.add_all(
            [
                AcademicQuizAnswer(
                    attempt_id=attempt.id,
                    question_id=question_id,
                    selected_option=selected_option,
                    is_correct=is_correct,
                )
                for question_id, selected_option, is_correct in answer_records
            ]
        )
        db.commit()
        db.refresh(attempt)
        return QuizAttemptResponse(
            attempt_id=attempt.id,
            score=score,
            total_questions=total_questions,
            percentage=percentage,
            submitted_at=attempt.submitted_at,
            answers=result_items,
        )

    def _get_requested_materials(
        self,
        db: Session,
        material_ids: list[str] | None,
    ) -> list[StudyMaterial]:
        statement = select(StudyMaterial).order_by(StudyMaterial.created_at.desc())
        if material_ids:
            materials = list(
                db.scalars(statement.where(StudyMaterial.id.in_(set(material_ids))))
            )
            if len(materials) != len(set(material_ids)):
                raise StudyMaterialNotFound
            return materials
        return list(db.scalars(statement))

    def _build_quiz_response(
        self,
        quiz: AcademicQuiz,
        filename: str,
        questions: list[AcademicQuizQuestion],
    ) -> QuizResponse:
        return QuizResponse(
            id=quiz.id,
            material_id=quiz.material_id,
            material_filename=filename,
            created_at=quiz.created_at,
            questions=[
                QuizQuestionResponse(
                    id=question.id,
                    position=question.position,
                    question=question.question,
                    options=question.options,
                )
                for question in questions
            ],
        )

    @staticmethod
    def _format_quiz_context(chunks: list[RetrievedChunk]) -> str:
        return "\n\n".join(
            f"[Source: {chunk.filename}, page {chunk.page_number}]\n{chunk.text}"
            for chunk in chunks
        )

    @staticmethod
    def _source_references(chunks: list[RetrievedChunk]) -> list[SourceReference]:
        seen: set[tuple[str, int]] = set()
        sources = []
        for chunk in chunks:
            source_key = (chunk.material_id, chunk.page_number)
            if source_key in seen:
                continue
            seen.add(source_key)
            sources.append(
                SourceReference(
                    material_id=chunk.material_id,
                    filename=chunk.filename,
                    page_number=chunk.page_number,
                    chunk_index=chunk.chunk_index,
                )
            )
        return sources

    @staticmethod
    def _validate_embeddings(embeddings: list[list[float]], expected_count: int) -> None:
        if len(embeddings) != expected_count or not embeddings:
            raise AcademicAIProviderError("The AI provider returned invalid embeddings")
        dimension = len(embeddings[0])
        if not dimension or any(
            len(embedding) != dimension
            or any(not math.isfinite(value) for value in embedding)
            for embedding in embeddings
        ):
            raise AcademicAIProviderError("The AI provider returned invalid embeddings")


academic_assistance_agent = AcademicAssistanceAgent()
