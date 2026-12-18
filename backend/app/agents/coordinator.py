from datetime import UTC, datetime
from typing import Any, TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.attendance import attendance_agent
from app.agents.classroom import autonomous_classroom_agent
from app.agents.multilingual import multilingual_communication_agent
from app.api.schemas.academic import AcademicQuestionRequest
from app.api.schemas.attendance import AttendanceReportResponse
from app.api.schemas.classroom import ClassroomQuizSubmissionRequest
from app.api.schemas.coordinator import (
    AcademicQuestionTask,
    AttendanceReportTask,
    ClassroomCompleteAndReportTask,
    ClassroomLessonTask,
    ClassroomQuizEvaluateTask,
    ClassroomQuizGenerateTask,
    CoordinatorExecutionLog,
    CoordinatorExecutionLogList,
    CoordinatorExecutionResponse,
    CoordinatorTaskRequest,
)
from app.models.coordinator import CoordinatorTaskExecution
from app.models.user import User, UserRole


_TASK_AGENTS: dict[str, list[str]] = {
    "academic_question": ["multilingual", "academic"],
    "classroom_lesson": ["classroom", "multilingual", "academic"],
    "classroom_quiz_generate": ["classroom", "academic"],
    "classroom_quiz_evaluate": ["classroom", "multilingual"],
    "attendance_report": ["attendance"],
    "classroom_complete_and_report": ["classroom"],
}
_STUDENT_TASKS = {
    "academic_question",
    "classroom_lesson",
    "classroom_quiz_evaluate",
}


class CoordinatorPermissionDenied(Exception):
    pass


class CoordinatorExecutionFailure(Exception):
    def __init__(self, execution_id: str, cause: Exception) -> None:
        super().__init__(execution_id)
        self.execution_id = execution_id
        self.cause = cause


class CoordinatorState(TypedDict, total=False):
    request: CoordinatorTaskRequest
    db: Session
    user: User
    route: str
    result: dict[str, Any]


class CentralCoordinatorAgent:
    def __init__(self) -> None:
        graph = StateGraph(CoordinatorState)
        graph.add_node("route", self._route)
        task_nodes = {
            "academic_question": self._academic_question,
            "classroom_lesson": self._classroom_lesson,
            "classroom_quiz_generate": self._classroom_quiz_generate,
            "classroom_quiz_evaluate": self._classroom_quiz_evaluate,
            "attendance_report": self._attendance_report,
            "classroom_complete_and_report": self._classroom_complete_and_report,
        }
        for task_name, handler in task_nodes.items():
            graph.add_node(task_name, handler)
            graph.add_edge(task_name, END)
        graph.add_edge(START, "route")
        graph.add_conditional_edges(
            "route",
            self._select_route,
            {task_name: task_name for task_name in task_nodes},
        )
        self._graph = graph.compile()

    def execute(
        self,
        db: Session,
        user: User,
        request: CoordinatorTaskRequest,
    ) -> CoordinatorExecutionResponse:
        task = request.task
        if task in _STUDENT_TASKS:
            if user.role != UserRole.STUDENT:
                raise CoordinatorPermissionDenied
        elif user.role not in (UserRole.FACULTY, UserRole.ADMIN):
            raise CoordinatorPermissionDenied

        execution_id = str(uuid4())
        started_at = datetime.now(UTC)
        execution = CoordinatorTaskExecution(
            id=execution_id,
            actor_id=user.id,
            task=task,
            status="running",
            selected_agents=_TASK_AGENTS[task],
            started_at=started_at,
        )
        db.add(execution)
        db.commit()

        try:
            state = self._graph.invoke(
                {"request": request, "db": db, "user": user}
            )
            completed_at = datetime.now(UTC)
            execution.status = "completed"
            execution.completed_at = completed_at
            db.commit()
            return CoordinatorExecutionResponse(
                execution_id=execution_id,
                task=task,
                status="completed",
                selected_agents=_TASK_AGENTS[task],
                started_at=started_at,
                completed_at=completed_at,
                result=state["result"],
            )
        except Exception as error:
            db.rollback()
            try:
                failed_execution = db.get(CoordinatorTaskExecution, execution_id)
                if failed_execution is not None:
                    failed_execution.status = "failed"
                    failed_execution.completed_at = datetime.now(UTC)
                    failed_execution.error_code = self._error_code(error)
                    db.commit()
            except Exception:
                db.rollback()
                raise
            raise CoordinatorExecutionFailure(execution_id, error) from error

    def list_executions(
        self,
        db: Session,
        user_id: int,
        limit: int,
        offset: int,
    ) -> CoordinatorExecutionLogList:
        executions = list(
            db.scalars(
                select(CoordinatorTaskExecution)
                .where(CoordinatorTaskExecution.actor_id == user_id)
                .order_by(CoordinatorTaskExecution.started_at.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return CoordinatorExecutionLogList(
            executions=[
                CoordinatorExecutionLog(
                    execution_id=execution.id,
                    task=execution.task,
                    status=execution.status,
                    selected_agents=execution.selected_agents,
                    started_at=execution.started_at,
                    completed_at=execution.completed_at,
                    error_code=execution.error_code,
                )
                for execution in executions
            ]
        )

    @staticmethod
    def _route(state: CoordinatorState) -> dict[str, str]:
        return {"route": state["request"].task}

    @staticmethod
    def _select_route(state: CoordinatorState) -> str:
        return state["route"]

    @staticmethod
    def _serialize_result(result: Any) -> dict[str, Any]:
        return result.model_dump(mode="json")

    def _academic_question(self, state: CoordinatorState) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, AcademicQuestionTask):
            raise TypeError("Unexpected task model routed to academic questions")
        result = multilingual_communication_agent.answer_academic_question(
            state["db"],
            state["user"].id,
            AcademicQuestionRequest(
                question=request.question,
                material_ids=request.material_ids,
                simple_english=request.simple_english,
            ),
        )
        return {"result": self._serialize_result(result)}

    def _classroom_lesson(self, state: CoordinatorState) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, ClassroomLessonTask):
            raise TypeError("Unexpected task model routed to classroom lessons")
        result = autonomous_classroom_agent.present_lesson(
            state["db"],
            request.session_id,
            state["user"].id,
            request,
        )
        return {"result": self._serialize_result(result)}

    def _classroom_quiz_generate(self, state: CoordinatorState) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, ClassroomQuizGenerateTask):
            raise TypeError("Unexpected task model routed to classroom quiz generation")
        result = autonomous_classroom_agent.create_quiz(
            state["db"],
            request.session_id,
            state["user"].id,
            request,
        )
        return {"result": self._serialize_result(result)}

    def _classroom_quiz_evaluate(self, state: CoordinatorState) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, ClassroomQuizEvaluateTask):
            raise TypeError("Unexpected task model routed to classroom quiz evaluation")
        result = autonomous_classroom_agent.submit_quiz(
            state["db"],
            request.session_id,
            request.quiz_id,
            state["user"].id,
            ClassroomQuizSubmissionRequest(answers=request.answers),
        )
        return {"result": self._serialize_result(result)}

    def _attendance_report(self, state: CoordinatorState) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, AttendanceReportTask):
            raise TypeError("Unexpected task model routed to attendance reporting")
        sessions_held, students = attendance_agent.get_subject_report(
            state["db"],
            request.subject,
            request.class_name,
        )
        result = AttendanceReportResponse(
            subject=request.subject,
            class_name=request.class_name,
            sessions_held=sessions_held,
            students=students,
        )
        return {"result": self._serialize_result(result)}

    def _classroom_complete_and_report(
        self,
        state: CoordinatorState,
    ) -> dict[str, Any]:
        request = state["request"]
        if not isinstance(request, ClassroomCompleteAndReportTask):
            raise TypeError("Unexpected task model routed to classroom completion")
        completion = autonomous_classroom_agent.complete_session(
            state["db"],
            request.session_id,
            state["user"].id,
        )
        report = autonomous_classroom_agent.get_report(
            state["db"],
            request.session_id,
        )
        return {
            "result": {
                "completion": self._serialize_result(completion),
                "report": self._serialize_result(report),
            }
        }

    @staticmethod
    def _error_code(error: Exception) -> str:
        known_error_codes = {
            "UnsupportedLanguage": "unsupported_language",
            "NoRelevantStudyMaterial": "no_relevant_study_material",
            "StudyMaterialNotFound": "study_material_not_found",
            "EmbeddingModelMismatch": "embedding_model_mismatch",
            "ClassroomSessionNotFound": "classroom_session_not_found",
            "ClassroomStudentNotEnrolled": "classroom_student_not_enrolled",
            "ClassroomSessionNotActive": "classroom_session_not_active",
            "ClassroomSessionCompleted": "classroom_session_completed",
            "ClassroomQuizNotFound": "classroom_quiz_not_found",
            "InvalidClassroomQuizSubmission": "invalid_quiz_submission",
            "ClassroomCoordinatorNotConfigured": "coordinator_not_configured",
            "AcademicAIConfigurationError": "ai_not_configured",
            "AcademicAIRateLimitError": "ai_rate_limited",
            "AcademicAIProviderError": "ai_provider_error",
            "AcademicVectorStoreError": "academic_storage_error",
        }
        return known_error_codes.get(type(error).__name__, "agent_execution_failed")


central_coordinator_agent = CentralCoordinatorAgent()
