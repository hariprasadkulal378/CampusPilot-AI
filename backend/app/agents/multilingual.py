from sqlalchemy.orm import Session

from app.api.schemas.academic import AcademicQuestionRequest
from app.api.schemas.multilingual import (
    DetectedLanguage,
    LanguageDetectionResponse,
    LanguagePreferenceResponse,
    MultilingualAcademicAnswerResponse,
    SupportedLanguage,
    TranslationResponse,
)
from app.agents.academic import academic_assistance_agent
from app.models.multilingual import StudentLanguagePreference
from app.services.academic_ai import get_academic_ai_provider


class UnsupportedLanguage(Exception):
    pass


class MultilingualCommunicationAgent:
    def translate_fields(
        self,
        texts: list[str],
        source_language: SupportedLanguage,
        target_language: SupportedLanguage,
    ) -> list[str]:
        if source_language == target_language:
            return texts
        return get_academic_ai_provider().translate_texts(
            texts,
            source_language,
            target_language,
        )

    def detect_language(self, text: str) -> LanguageDetectionResponse:
        detected = get_academic_ai_provider().detect_language(text)
        supported_language = (
            SupportedLanguage(detected.value)
            if detected != DetectedLanguage.OTHER
            else None
        )
        return LanguageDetectionResponse(
            detected_language=detected,
            supported_language=supported_language,
            supported=supported_language is not None,
            message=(
                None
                if supported_language is not None
                else "Supported languages are English, Kannada, and Hindi."
            ),
        )

    def translate_text(
        self,
        text: str,
        target_language: SupportedLanguage,
    ) -> TranslationResponse:
        provider = get_academic_ai_provider()
        detected = provider.detect_language(text)
        if detected == DetectedLanguage.OTHER:
            raise UnsupportedLanguage
        source_language = SupportedLanguage(detected.value)
        translated_text = provider.translate_text(
            text,
            source_language,
            target_language,
        )
        return TranslationResponse(
            translated_text=translated_text,
            source_language=source_language,
            target_language=target_language,
        )

    def get_preference(self, db: Session, student_id: int) -> LanguagePreferenceResponse:
        preference = db.get(StudentLanguagePreference, student_id)
        return LanguagePreferenceResponse(
            preferred_language=(
                SupportedLanguage(preference.preferred_language)
                if preference is not None
                else SupportedLanguage.ENGLISH
            )
        )

    def set_preference(
        self,
        db: Session,
        student_id: int,
        preferred_language: SupportedLanguage,
    ) -> LanguagePreferenceResponse:
        preference = db.get(StudentLanguagePreference, student_id)
        if preference is None:
            preference = StudentLanguagePreference(
                student_id=student_id,
                preferred_language=preferred_language.value,
            )
            db.add(preference)
        else:
            preference.preferred_language = preferred_language.value
        db.commit()
        return LanguagePreferenceResponse(preferred_language=preferred_language)

    def answer_academic_question(
        self,
        db: Session,
        student_id: int,
        request: AcademicQuestionRequest,
    ) -> MultilingualAcademicAnswerResponse:
        provider = get_academic_ai_provider()
        detected = provider.detect_language(request.question)
        if detected == DetectedLanguage.OTHER:
            raise UnsupportedLanguage

        input_language = SupportedLanguage(detected.value)
        response_language = self.get_preference(db, student_id).preferred_language
        english_question = provider.translate_text(
            request.question,
            input_language,
            SupportedLanguage.ENGLISH,
        )
        academic_response = academic_assistance_agent.answer_question(
            db,
            request.model_copy(update={"question": english_question}),
        )
        answer = provider.translate_text(
            academic_response.answer,
            SupportedLanguage.ENGLISH,
            response_language,
        )
        return MultilingualAcademicAnswerResponse(
            answer=answer,
            sources=academic_response.sources,
            detected_language=input_language,
            response_language=response_language,
        )


multilingual_communication_agent = MultilingualCommunicationAgent()
