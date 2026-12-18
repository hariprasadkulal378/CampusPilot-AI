from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.agents.academic import (
    EmbeddingModelMismatch,
    NoRelevantStudyMaterial,
    academic_assistance_agent,
)
from app.agents.multilingual import multilingual_communication_agent
from app.api.schemas.academic import AcademicQuestionRequest, GeneratedLessonPlan
from app.api.schemas.classroom import (
    ClassroomLessonRequest,
    ClassroomLessonResponse,
    ClassroomLessonSection,
    ClassroomMaterialAssignmentResponse,
    ClassroomParticipantReport,
    ClassroomQuestionRequest,
    ClassroomQuizAnswerResult,
    ClassroomQuizAttemptResponse,
    ClassroomQuizCreateRequest,
    ClassroomQuizQuestionResponse,
    ClassroomQuizResponse,
    ClassroomQuizSubmissionRequest,
    ClassroomSessionCreateRequest,
    ClassroomSessionReport,
    ClassroomSessionResponse,
    ClassroomSessionStatus,
    ClassroomSessionUpdateRequest,
    DepartmentNotificationListResponse,
    DepartmentNotificationResponse,
    NotificationReadResponse,
    SessionCompletionResponse,
)
from app.api.schemas.multilingual import (
    MultilingualAcademicAnswerResponse,
    SupportedLanguage,
)
from app.models.academic import StudyMaterial
from app.models.attendance import StudentEnrollment
from app.models.classroom import (
    ClassroomActivity,
    ClassroomQuiz,
    ClassroomQuizAnswer,
    ClassroomQuizAttempt,
    ClassroomQuizQuestion,
    ClassroomSession,
    ClassroomSessionMaterial,
    DepartmentNotification,
)
from app.models.user import User, UserRole


class ClassroomSessionNotFound(Exception):
    pass


class ClassroomStudentNotEnrolled(Exception):
    pass


class ClassroomSessionNotActive(Exception):
    pass


class ClassroomSessionCompleted(Exception):
    pass


class ClassroomSessionAlreadyStarted(Exception):
    pass


class InvalidClassroomSchedule(Exception):
    pass


class ClassroomMaterialsNotAssigned(Exception):
    pass


class ClassroomStudyMaterialNotFound(Exception):
    pass


class ClassroomQuizNotFound(Exception):
    pass


class InvalidClassroomQuizSubmission(Exception):
    pass


class DepartmentNotificationNotFound(Exception):
    pass


class ClassroomCoordinatorNotConfigured(Exception):
    pass


class AutonomousClassroomAgent:
    def create_session(
        self,
        db: Session,
        request: ClassroomSessionCreateRequest,
        created_by_id: int,
    ) -> ClassroomSessionResponse:
        scheduled_start = request.scheduled_start.astimezone(UTC)
        scheduled_end = request.scheduled_end.astimezone(UTC)
        if scheduled_end <= datetime.now(UTC):
            raise InvalidClassroomSchedule
        classroom_session = ClassroomSession(
            title=request.title,
            subject=request.subject,
            class_name=request.class_name,
            scheduled_start=scheduled_start,
            scheduled_end=scheduled_end,
            created_by_id=created_by_id,
            created_at=datetime.now(UTC),
        )
        db.add(classroom_session)
        db.commit()
        db.refresh(classroom_session)
        return self._session_response(db, classroom_session)

    def list_sessions(
        self,
        db: Session,
        current_user: User,
    ) -> list[ClassroomSessionResponse]:
        statement = select(ClassroomSession)
        if current_user.role == UserRole.STUDENT:
            statement = (
                statement.join(
                    StudentEnrollment,
                    (StudentEnrollment.subject == ClassroomSession.subject)
                    & (StudentEnrollment.class_name == ClassroomSession.class_name),
                )
                .where(StudentEnrollment.student_id == current_user.id)
            )
        sessions = list(
            db.scalars(statement.order_by(ClassroomSession.scheduled_start.desc()))
        )
        return [self._session_response(db, session) for session in sessions]

    def update_session(
        self,
        db: Session,
        session_id: int,
        request: ClassroomSessionUpdateRequest,
    ) -> ClassroomSessionResponse:
        classroom_session = self._get_session(db, session_id)
        if classroom_session.completed_at is not None:
            raise ClassroomSessionCompleted
        now = datetime.now(UTC)
        current_start = self._as_utc(classroom_session.scheduled_start)
        if now >= current_start:
            raise ClassroomSessionAlreadyStarted

        scheduled_start = (
            request.scheduled_start.astimezone(UTC)
            if request.scheduled_start is not None
            else current_start
        )
        scheduled_end = (
            request.scheduled_end.astimezone(UTC)
            if request.scheduled_end is not None
            else self._as_utc(classroom_session.scheduled_end)
        )
        if scheduled_start <= now or scheduled_end <= now or scheduled_end <= scheduled_start:
            raise InvalidClassroomSchedule
        if request.title is not None:
            classroom_session.title = request.title
        classroom_session.scheduled_start = scheduled_start
        classroom_session.scheduled_end = scheduled_end
        db.commit()
        db.refresh(classroom_session)
        return self._session_response(db, classroom_session)

    def get_session(
        self,
        db: Session,
        session_id: int,
        current_user: User,
    ) -> ClassroomSessionResponse:
        classroom_session = self._get_session(db, session_id)
        self._require_enrolled_if_student(db, classroom_session, current_user)
        return self._session_response(db, classroom_session)

    def assign_materials(
        self,
        db: Session,
        session_id: int,
        material_ids: list[str],
        assigned_by_id: int,
    ) -> ClassroomMaterialAssignmentResponse:
        classroom_session = self._get_session(db, session_id)
        if classroom_session.completed_at is not None:
            raise ClassroomSessionCompleted
        if datetime.now(UTC) >= self._as_utc(classroom_session.scheduled_start):
            raise ClassroomSessionAlreadyStarted

        materials = list(
            db.scalars(select(StudyMaterial).where(StudyMaterial.id.in_(material_ids)))
        )
        if len(materials) != len(set(material_ids)):
            raise ClassroomStudyMaterialNotFound

        existing_ids = set(
            db.scalars(
                select(ClassroomSessionMaterial.material_id).where(
                    ClassroomSessionMaterial.classroom_session_id == session_id
                )
            )
        )
        db.add_all(
            [
                ClassroomSessionMaterial(
                    classroom_session_id=session_id,
                    material_id=material_id,
                    assigned_by_id=assigned_by_id,
                    assigned_at=datetime.now(UTC),
                )
                for material_id in material_ids
                if material_id not in existing_ids
            ]
        )
        db.commit()
        return ClassroomMaterialAssignmentResponse(
            session_id=session_id,
            material_ids=self._assigned_material_ids(db, session_id),
        )

    def ask_question(
        self,
        db: Session,
        session_id: int,
        student_id: int,
        request: ClassroomQuestionRequest,
    ) -> MultilingualAcademicAnswerResponse:
        classroom_session = self._active_session(db, session_id, student_id)
        material_ids = self._require_assigned_materials(db, classroom_session.id)
        response = multilingual_communication_agent.answer_academic_question(
            db,
            student_id,
            AcademicQuestionRequest(
                question=request.question,
                material_ids=material_ids,
                simple_english=request.simple_english,
            ),
        )
        self._record_activity(db, session_id, student_id, "question_asked")
        db.commit()
        return response

    def present_lesson(
        self,
        db: Session,
        session_id: int,
        student_id: int,
        request: ClassroomLessonRequest,
    ) -> ClassroomLessonResponse:
        classroom_session = self._active_session(db, session_id, student_id)
        material_ids = self._require_assigned_materials(db, classroom_session.id)
        topic = multilingual_communication_agent.translate_text(
            request.topic,
            SupportedLanguage.ENGLISH,
        )
        lesson, sources = academic_assistance_agent.create_lesson_plan(
            db,
            topic.translated_text,
            material_ids,
            request.simple_english,
        )
        language = multilingual_communication_agent.get_preference(
            db,
            student_id,
        ).preferred_language
        translated_lesson = self._translate_lesson(lesson, language)
        self._record_activity(db, session_id, student_id, "lesson_requested")
        db.commit()
        return ClassroomLessonResponse(
            session_id=session_id,
            topic=translated_lesson.topic,
            learning_objectives=translated_lesson.learning_objectives,
            sections=[
                ClassroomLessonSection(
                    title=section.title,
                    explanation=section.explanation,
                    key_points=section.key_points,
                )
                for section in translated_lesson.sections
            ],
            recap=translated_lesson.recap,
            response_language=language.value,
            sources=sources,
        )

    def create_quiz(
        self,
        db: Session,
        session_id: int,
        created_by_id: int,
        request: ClassroomQuizCreateRequest,
    ) -> ClassroomQuizResponse:
        classroom_session = self._get_session(db, session_id)
        if classroom_session.completed_at is not None:
            raise ClassroomSessionCompleted
        if datetime.now(UTC) >= self._as_utc(classroom_session.scheduled_end):
            raise ClassroomSessionNotActive
        material_ids = self._require_assigned_materials(db, session_id)
        generated = academic_assistance_agent.create_quiz_questions(
            db,
            material_ids,
            request.question_count,
            request.simple_english,
        )
        quiz = ClassroomQuiz(
            classroom_session_id=session_id,
            created_by_id=created_by_id,
            title=f"Practice quiz: {classroom_session.title}",
            created_at=datetime.now(UTC),
        )
        db.add(quiz)
        db.flush()
        questions = [
            ClassroomQuizQuestion(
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
        return self._quiz_response(
            db,
            quiz,
            SupportedLanguage.ENGLISH,
        )

    def list_quizzes(
        self,
        db: Session,
        session_id: int,
        student_id: int,
    ) -> list[ClassroomQuizResponse]:
        classroom_session = self._get_session(db, session_id)
        self._require_enrollment(db, classroom_session, student_id)
        language = multilingual_communication_agent.get_preference(
            db,
            student_id,
        ).preferred_language
        quizzes = list(
            db.scalars(
                select(ClassroomQuiz)
                .where(ClassroomQuiz.classroom_session_id == session_id)
                .order_by(ClassroomQuiz.created_at)
            )
        )
        return [self._quiz_response(db, quiz, language) for quiz in quizzes]

    def submit_quiz(
        self,
        db: Session,
        session_id: int,
        quiz_id: int,
        student_id: int,
        request: ClassroomQuizSubmissionRequest,
    ) -> ClassroomQuizAttemptResponse:
        classroom_session = self._active_session(db, session_id, student_id)
        quiz = db.scalar(
            select(ClassroomQuiz).where(
                ClassroomQuiz.id == quiz_id,
                ClassroomQuiz.classroom_session_id == classroom_session.id,
            )
        )
        if quiz is None:
            raise ClassroomQuizNotFound
        questions = self._quiz_questions(db, quiz.id)
        question_ids = {question.id for question in questions}
        submitted_answers = {
            answer.question_id: answer.selected_option for answer in request.answers
        }
        if not set(submitted_answers).issubset(question_ids):
            raise InvalidClassroomQuizSubmission

        raw_results = [
            ClassroomQuizAnswerResult(
                question_id=question.id,
                selected_option=submitted_answers.get(question.id),
                correct_option=question.correct_option,
                is_correct=submitted_answers.get(question.id) == question.correct_option,
                explanation=question.explanation,
            )
            for question in questions
        ]
        score = sum(result.is_correct for result in raw_results)
        total_questions = len(questions)
        percentage = round(score * 100 / total_questions, 2) if total_questions else 0.0
        language = multilingual_communication_agent.get_preference(
            db,
            student_id,
        ).preferred_language
        explanations = multilingual_communication_agent.translate_fields(
            [result.explanation for result in raw_results],
            SupportedLanguage.ENGLISH,
            language,
        )
        results = [
            result.model_copy(update={"explanation": explanations[index]})
            for index, result in enumerate(raw_results)
        ]

        attempt = ClassroomQuizAttempt(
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
                ClassroomQuizAnswer(
                    attempt_id=attempt.id,
                    question_id=question.id,
                    selected_option=submitted_answers.get(question.id),
                    is_correct=submitted_answers.get(question.id) == question.correct_option,
                )
                for question in questions
            ]
        )
        self._record_activity(
            db,
            session_id,
            student_id,
            "quiz_attempted",
            {"quiz_id": quiz.id},
        )
        db.commit()
        db.refresh(attempt)
        return ClassroomQuizAttemptResponse(
            attempt_id=attempt.id,
            quiz_id=quiz.id,
            score=score,
            total_questions=total_questions,
            percentage=percentage,
            submitted_at=self._as_utc(attempt.submitted_at),
            answers=results,
        )

    def get_report(self, db: Session, session_id: int) -> ClassroomSessionReport:
        classroom_session = self._get_session(db, session_id)
        enrollments = list(
            db.scalars(
                select(StudentEnrollment).where(
                    StudentEnrollment.subject == classroom_session.subject,
                    StudentEnrollment.class_name == classroom_session.class_name,
                )
            )
        )
        student_ids = [enrollment.student_id for enrollment in enrollments]
        students_by_id = {
            student.id: student
            for student in db.scalars(select(User).where(User.id.in_(student_ids)))
        } if student_ids else {}
        activity_rows = (
            list(
                db.scalars(
                    select(ClassroomActivity).where(
                        ClassroomActivity.classroom_session_id == session_id,
                        ClassroomActivity.actor_id.in_(student_ids),
                        ClassroomActivity.activity_type.in_(
                            ("lesson_requested", "question_asked", "quiz_attempted")
                        ),
                    )
                )
            )
            if student_ids
            else []
        )
        quiz_attempts = list(
            db.scalars(
                select(ClassroomQuizAttempt)
                .join(ClassroomQuiz, ClassroomQuiz.id == ClassroomQuizAttempt.quiz_id)
                .where(ClassroomQuiz.classroom_session_id == session_id)
            )
        )
        activities_by_student: dict[int, list[ClassroomActivity]] = defaultdict(list)
        for activity in activity_rows:
            activities_by_student[activity.actor_id].append(activity)
        attempts_by_student: dict[int, list[ClassroomQuizAttempt]] = defaultdict(list)
        for attempt in quiz_attempts:
            attempts_by_student[attempt.student_id].append(attempt)

        participant_reports = []
        for student_id in student_ids:
            activities = activities_by_student[student_id]
            attempts = attempts_by_student[student_id]
            student = students_by_id[student_id]
            participant_reports.append(
                ClassroomParticipantReport(
                    student_id=student_id,
                    student_name=student.name,
                    activity_count=len(activities),
                    questions_asked=sum(
                        activity.activity_type == "question_asked"
                        for activity in activities
                    ),
                    lessons_requested=sum(
                        activity.activity_type == "lesson_requested"
                        for activity in activities
                    ),
                    quiz_attempts=len(attempts),
                    average_quiz_percentage=(
                        round(
                            sum(attempt.percentage for attempt in attempts) / len(attempts),
                            2,
                        )
                        if attempts
                        else None
                    ),
                )
            )
        participant_reports.sort(
            key=lambda report: (report.student_name.casefold(), report.student_id)
        )
        all_attempts = len(quiz_attempts)
        activity_total = len(activity_rows)
        return ClassroomSessionReport(
            session=self._session_response(db, classroom_session),
            enrolled_students=len(enrollments),
            participants=sum(report.activity_count > 0 for report in participant_reports),
            total_activities=activity_total,
            questions_asked=sum(
                activity.activity_type == "question_asked" for activity in activity_rows
            ),
            lessons_requested=sum(
                activity.activity_type == "lesson_requested" for activity in activity_rows
            ),
            quiz_attempts=all_attempts,
            average_quiz_percentage=(
                round(sum(attempt.percentage for attempt in quiz_attempts) / all_attempts, 2)
                if all_attempts
                else None
            ),
            students=participant_reports,
        )

    def complete_session(
        self,
        db: Session,
        session_id: int,
        completed_by_id: int,
    ) -> SessionCompletionResponse:
        classroom_session = self._get_session(db, session_id)
        notification_count = 0
        if classroom_session.completed_at is None:
            admins = list(
                db.scalars(
                    select(User).where(
                        User.role == UserRole.ADMIN,
                        User.is_active.is_(True),
                    )
                )
            )
            if not admins:
                raise ClassroomCoordinatorNotConfigured
            completed_at = datetime.now(UTC)
            result = db.execute(
                update(ClassroomSession)
                .where(
                    ClassroomSession.id == session_id,
                    ClassroomSession.completed_at.is_(None),
                )
                .values(completed_at=completed_at)
            )
            if result.rowcount == 1:
                classroom_session.completed_at = completed_at
                db.add_all(
                    [
                        DepartmentNotification(
                            classroom_session_id=session_id,
                            admin_id=admin.id,
                            session_title=classroom_session.title,
                            subject=classroom_session.subject,
                            class_name=classroom_session.class_name,
                            completed_at=completed_at,
                            created_at=completed_at,
                        )
                        for admin in admins
                    ]
                )
                self._record_activity(
                    db,
                    session_id,
                    completed_by_id,
                    "session_completed",
                )
                db.commit()
                notification_count = len(admins)
            else:
                db.rollback()
                classroom_session = self._get_session(db, session_id)
        db.refresh(classroom_session)
        return SessionCompletionResponse(
            session=self._session_response(db, classroom_session),
            notifications_created=notification_count,
        )

    def list_notifications(
        self,
        db: Session,
        admin_id: int,
    ) -> DepartmentNotificationListResponse:
        notifications = list(
            db.scalars(
                select(DepartmentNotification)
                .where(DepartmentNotification.admin_id == admin_id)
                .order_by(DepartmentNotification.created_at.desc())
            )
        )
        return DepartmentNotificationListResponse(
            notifications=[
                self._notification_response(notification)
                for notification in notifications
            ]
        )

    def mark_notification_read(
        self,
        db: Session,
        notification_id: int,
        admin_id: int,
    ) -> NotificationReadResponse:
        notification = db.scalar(
            select(DepartmentNotification).where(
                DepartmentNotification.id == notification_id,
                DepartmentNotification.admin_id == admin_id,
            )
        )
        if notification is None:
            raise DepartmentNotificationNotFound
        if notification.read_at is None:
            notification.read_at = datetime.now(UTC)
            db.commit()
        return NotificationReadResponse(
            id=notification.id,
            read_at=self._as_utc(notification.read_at),
        )

    def _active_session(
        self,
        db: Session,
        session_id: int,
        student_id: int,
    ) -> ClassroomSession:
        classroom_session = self._get_session(db, session_id)
        self._require_enrollment(db, classroom_session, student_id)
        now = datetime.now(UTC)
        if classroom_session.completed_at is not None:
            raise ClassroomSessionCompleted
        if not (
            self._as_utc(classroom_session.scheduled_start)
            <= now
            < self._as_utc(classroom_session.scheduled_end)
        ):
            raise ClassroomSessionNotActive
        return classroom_session

    def _get_session(self, db: Session, session_id: int) -> ClassroomSession:
        classroom_session = db.get(ClassroomSession, session_id)
        if classroom_session is None:
            raise ClassroomSessionNotFound
        return classroom_session

    def _require_enrollment(
        self,
        db: Session,
        classroom_session: ClassroomSession,
        student_id: int,
    ) -> None:
        enrollment = db.scalar(
            select(StudentEnrollment.id).where(
                StudentEnrollment.student_id == student_id,
                StudentEnrollment.subject == classroom_session.subject,
                StudentEnrollment.class_name == classroom_session.class_name,
            )
        )
        if enrollment is None:
            raise ClassroomStudentNotEnrolled

    def _require_enrolled_if_student(
        self,
        db: Session,
        classroom_session: ClassroomSession,
        current_user: User,
    ) -> None:
        if current_user.role == UserRole.STUDENT:
            self._require_enrollment(db, classroom_session, current_user.id)

    def _require_assigned_materials(self, db: Session, session_id: int) -> list[str]:
        material_ids = self._assigned_material_ids(db, session_id)
        if not material_ids:
            raise ClassroomMaterialsNotAssigned
        return material_ids

    def _assigned_material_ids(self, db: Session, session_id: int) -> list[str]:
        return list(
            db.scalars(
                select(ClassroomSessionMaterial.material_id)
                .where(ClassroomSessionMaterial.classroom_session_id == session_id)
                .order_by(ClassroomSessionMaterial.assigned_at)
            )
        )

    def _quiz_response(
        self,
        db: Session,
        quiz: ClassroomQuiz,
        language: SupportedLanguage,
    ) -> ClassroomQuizResponse:
        questions = self._quiz_questions(db, quiz.id)
        strings = [
            value
            for question in questions
            for value in (question.question, *question.options)
        ]
        translated = multilingual_communication_agent.translate_fields(
            strings,
            SupportedLanguage.ENGLISH,
            language,
        )
        index = 0
        response_questions = []
        for question in questions:
            translated_question = translated[index]
            translated_options = translated[index + 1 : index + 5]
            index += 5
            response_questions.append(
                ClassroomQuizQuestionResponse(
                    id=question.id,
                    position=question.position,
                    question=translated_question,
                    options=translated_options,
                )
            )
        return ClassroomQuizResponse(
            id=quiz.id,
            session_id=quiz.classroom_session_id,
            title=quiz.title,
            created_at=self._as_utc(quiz.created_at),
            questions=response_questions,
        )

    @staticmethod
    def _quiz_questions(db: Session, quiz_id: int) -> list[ClassroomQuizQuestion]:
        return list(
            db.scalars(
                select(ClassroomQuizQuestion)
                .where(ClassroomQuizQuestion.quiz_id == quiz_id)
                .order_by(ClassroomQuizQuestion.position)
            )
        )

    def _translate_lesson(
        self,
        lesson: GeneratedLessonPlan,
        language: SupportedLanguage,
    ) -> GeneratedLessonPlan:
        texts = [lesson.topic, *lesson.learning_objectives]
        for section in lesson.sections:
            texts.extend((section.title, section.explanation, *section.key_points))
        texts.append(lesson.recap)
        translated = multilingual_communication_agent.translate_fields(
            texts,
            SupportedLanguage.ENGLISH,
            language,
        )
        index = 0
        topic = translated[index]
        index += 1
        objectives = translated[index : index + len(lesson.learning_objectives)]
        index += len(lesson.learning_objectives)
        sections = []
        for section in lesson.sections:
            title, explanation = translated[index : index + 2]
            index += 2
            key_points = translated[index : index + len(section.key_points)]
            index += len(section.key_points)
            sections.append(
                {
                    "title": title,
                    "explanation": explanation,
                    "key_points": key_points,
                }
            )
        return GeneratedLessonPlan(
            topic=topic,
            learning_objectives=objectives,
            sections=sections,
            recap=translated[index],
        )

    def _session_response(
        self,
        db: Session,
        classroom_session: ClassroomSession,
    ) -> ClassroomSessionResponse:
        now = datetime.now(UTC)
        if classroom_session.completed_at is not None:
            session_status = ClassroomSessionStatus.COMPLETED
        elif now < self._as_utc(classroom_session.scheduled_start):
            session_status = ClassroomSessionStatus.SCHEDULED
        elif now < self._as_utc(classroom_session.scheduled_end):
            session_status = ClassroomSessionStatus.ACTIVE
        else:
            session_status = ClassroomSessionStatus.AWAITING_COMPLETION
        return ClassroomSessionResponse(
            id=classroom_session.id,
            title=classroom_session.title,
            subject=classroom_session.subject,
            class_name=classroom_session.class_name,
            scheduled_start=self._as_utc(classroom_session.scheduled_start),
            scheduled_end=self._as_utc(classroom_session.scheduled_end),
            status=session_status,
            created_by_id=classroom_session.created_by_id,
            created_at=self._as_utc(classroom_session.created_at),
            completed_at=(
                self._as_utc(classroom_session.completed_at)
                if classroom_session.completed_at is not None
                else None
            ),
            assigned_material_ids=self._assigned_material_ids(db, classroom_session.id),
        )

    @staticmethod
    def _notification_response(
        notification: DepartmentNotification,
    ) -> DepartmentNotificationResponse:
        return DepartmentNotificationResponse(
            id=notification.id,
            session_id=notification.classroom_session_id,
            session_title=notification.session_title,
            subject=notification.subject,
            class_name=notification.class_name,
            completed_at=AutonomousClassroomAgent._as_utc(notification.completed_at),
            created_at=AutonomousClassroomAgent._as_utc(notification.created_at),
            read_at=(
                AutonomousClassroomAgent._as_utc(notification.read_at)
                if notification.read_at is not None
                else None
            ),
        )

    @staticmethod
    def _record_activity(
        db: Session,
        session_id: int,
        actor_id: int,
        activity_type: str,
        details: dict[str, int | str] | None = None,
    ) -> None:
        db.add(
            ClassroomActivity(
                classroom_session_id=session_id,
                actor_id=actor_id,
                activity_type=activity_type,
                details=details,
                created_at=datetime.now(UTC),
            )
        )

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value.astimezone(UTC)


autonomous_classroom_agent = AutonomousClassroomAgent()
