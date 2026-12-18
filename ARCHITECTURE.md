# CampusPilot AI Architecture

## 1. Project scope

CampusPilot AI is a college mini project for smart campus and autonomous
classroom management. Its five cooperating agents are:

1. **Attendance Management Agent** — attendance-related workflows and records.
2. **Multilingual Communication Agent** — campus communication across supported
   languages.
3. **Academic Assistance Agent** — academic questions grounded in approved
   learning resources.
4. **Autonomous Classroom Agent** — classroom operations and room-related
   workflows.
5. **Central Coordinator Agent** — request routing, shared context, and
   coordination of agent results.

The current backend includes authentication, the deterministic Attendance
Management Agent, the Academic Assistance Agent, the Multilingual
Communication Agent for English, Kannada, and Hindi, and the Central
Coordinator. Academic and multilingual workflows use a configurable
OpenAI-compatible or Google Gemini model provider. Autonomous Classroom is
implemented with scheduled sessions, approved material
assignments, multilingual grounded lessons and Q&A, quizzes, participation
reports, and in-app completion notifications. The LangGraph Central Coordinator
routes authenticated tasks to the existing agents and records execution
metadata. No placeholder AI responses or translations are used.

## 2. Architectural approach

Use a modular monolith for the initial release. The FastAPI application is the
single backend deployment and owns the API, coordination workflow, agent
modules, data access, and integrations. The React application communicates
through HTTP API routes. SQLite is the relational store; ChromaDB is a separate
vector store for retrieval. LangGraph routes coordinator tasks to existing
agent operations and provides task-specific multi-agent workflows.

```text
React + Vite client
       |
       | HTTP / JSON
       v
FastAPI API layer
       |
       +---- Attendance Management Agent
       +---- Multilingual Communication Agent ---- OpenAI/Gemini provider
       |           |                                  +---- ChromaDB
       |           +---- Academic Assistance Agent
       +---- Autonomous Classroom Agent
       |           +---- Academic Assistance Agent
       |           +---- Multilingual Communication Agent
       |           +---- Attendance enrollment roster
       +---- Shared services and typed contracts
                +---- SQLite (operational records)
                +---- Scikit-learn (specific ML tasks; planned)

       Central Coordinator (LangGraph)
```

The central coordinator owns general task routing and cross-domain sequencing.
Agents expose narrow, typed interfaces; the Autonomous Classroom Agent retains
its domain-specific lesson, quiz, and session operations, while the central
coordinator invokes those existing workflows rather than reproducing their
business logic. Shared services provide persistence, retrieval, model access,
and policy checks; they should not contain agent-specific orchestration.

## 3. Proposed source layout

```text
CampusPilot-AI/
├── ARCHITECTURE.md
├── README.md
├── .gitignore
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── app/
│   │   ├── main.py                 # FastAPI application entry point
│   │   ├── api/
│   │   │   ├── routes/             # Auth, attendance, academic, multilingual, classroom, coordinator
│   │   │   ├── schemas/            # Pydantic request/response contracts
│   │   │   └── dependencies.py     # Authentication and role checks
│   │   ├── agents/                 # Attendance, academic, multilingual, classroom, coordinator
│   │   ├── core/                   # Settings, SQLite, password/JWT helpers
│   │   ├── models/                 # Users, attendance, preferences, materials, classroom
│   │   ├── repositories/           # SQLite and ChromaDB access boundaries
│   │   └── services/               # Auth, PDF processing, shared AI provider
│   ├── tests/
│   └── pytest.ini
├── frontend/
│   ├── package.json
│   ├── index.html
│   └── src/
│       ├── api/                    # Typed backend client
│       ├── components/             # Shared UI components
│       ├── features/               # Feature-oriented UI modules
│       ├── pages/                  # Route-level screens
│       └── types/                  # Shared frontend types
```

## 4. Agent and coordinator contracts

Each agent is implemented as an independent module in
`backend/app/agents/`, with its own input/output schema, dependencies, and
focused tests. Agent code should not own API routing or database connection
setup.

The LangGraph coordinator in `backend/app/agents/coordinator.py`:

1. Accept a validated user or system request from the API.
2. Build an explicit shared workflow state with request and trace identifiers.
3. Select and invoke only the agent(s) needed for that request.
4. Apply cross-agent policy and error handling at workflow boundaries.
5. Return a structured result and persist execution status, selected agents,
   timestamps, and a sanitized error code when a task fails.

Agent outputs should be typed data, not unstructured strings alone. The API
layer translates implemented agent results into stable HTTP responses. The
coordinator API accepts a discriminated task request and returns a structured
result with the execution ID and selected agents. Academic questions compose
the Multilingual and Academic agents; classroom lesson and quiz workflows
delegate to the Autonomous Classroom Agent, which reuses its existing academic
and multilingual operations. Attendance reports route to the Attendance
Management Agent. Session completion and reporting combine the completion
response with the resulting classroom report.

Coordinator access mirrors the existing role policy: Students can ask academic
questions, request enrolled classroom lessons, and submit quiz answers;
Faculty/Admin can generate classroom quizzes, request attendance reports, and
complete classroom sessions. `GET /api/coordinator/executions` returns only the
authenticated user's execution history. Logs exclude request text, answers,
and generated content; they retain task type, selected agents, status,
timestamps, and a stable error category.

## 4.1 Authentication and role boundary

The backend uses a shared `users` table with a role discriminator and typed
Student, Faculty, and Admin ORM classes. The public registration endpoint
creates Student accounts only; it rejects client-supplied role fields to
prevent privilege escalation. Faculty and Admin accounts must be created via
trusted provisioning, not public self-registration. Passwords are stored as
bcrypt hashes, and signed access tokens are validated against the current
database user and role. JWT signing secrets are loaded from `backend/.env`;
they are never supplied as a code default.

## 4.2 Attendance Management Agent

The attendance agent is deterministic business logic exposed through
`/api/attendance`. Faculty/Admin can enroll students, create QR attendance
sessions, and view session records or subject/class reports. Students can only
submit a QR token as themselves and read their own history. There are no
student update/delete attendance routes.

Each QR token is generated from cryptographically secure randomness and stored
as a SHA-256 digest. The QR image contains the raw token; the backend checks
the digest and expiry on every attendance submission. A database uniqueness
constraint on `(session_id, student_id)` prevents duplicate marks, including
concurrent submissions.

The `student_enrollments` roster provides report denominators and includes
students with no marks. Reports count only expired sessions created at or
after a student's enrollment time; active sessions are excluded until they
expire. Percentages are per subject/class and return zero when no completed
sessions are eligible.

## 4.3 Academic Assistance Agent

The academic agent is exposed through `/api/academic`. Faculty/Admin can upload
PDF study materials; the backend validates extension, MIME type, file signature,
size, page count, and extractable text. It extracts page-aware text chunks and
embeds them with the configured provider before storing vectors and source
metadata in persistent ChromaDB collections. Original PDF bytes are not
retained, and scanned-image OCR is not implemented.

Students can ask questions against all indexed materials or selected material
IDs. Retrieval references are returned with the answer, and the provider is
instructed to answer only from retrieved excerpts. If retrieval finds no
sufficiently relevant content, the API reports that condition rather than
returning a fallback answer. A simple-English option is available for answers
and generated quizzes.

Students can generate multiple-choice quizzes from a material. Quiz answer
keys and explanations are not returned by the quiz retrieval endpoint.
Submissions are evaluated and persisted in SQLite, including per-answer
correctness and a calculated score/percentage. Students may access only their
own quizzes and attempts.

The provider boundary is defined in `backend/app/services/academic_ai.py`.
OpenAI-compatible and Google Gemini adapters share the same academic,
translation, and structured-generation behavior. Provider name, model IDs,
provider keys, optional OpenAI-compatible base URL, ChromaDB path, upload
limits, chunking, and retrieval settings are environment-configurable. The
backend selects one provider with `ACADEMIC_AI_PROVIDER`; its key is optional
at application startup, but AI operations return HTTP 503 when that provider
is not configured. Provider failures are surfaced as API errors, not converted
into mock responses, and provider rate limits return HTTP 429.

Gemini uses the official `google-genai` SDK. `gemini-embedding-001` is
configured with a fixed 768-dimensional output for both document and query
embeddings; vectors are normalized, with `RETRIEVAL_DOCUMENT` used for PDF
chunks and `RETRIEVAL_QUERY` for searches. ChromaDB collections are isolated by
embedding model, so materials must be re-uploaded after changing providers or
embedding models. Configure `GEMINI_API_KEY`, `GEMINI_CHAT_MODEL`, and
`GEMINI_EMBEDDING_MODEL` in the backend environment file. API keys are never
sent to or stored in the React application.

## 4.4 Multilingual Communication Agent

The multilingual agent is exposed through `/api/multilingual` and supports
English (`en`), Kannada (`kn`), and Hindi (`hi`). Its language detection and
translation operations use the existing configured AI provider and chat model;
no separate model key or translation dependency is required. Detection returns
`other` for unsupported or indeterminate input. Standalone translation and
academic questions reject unsupported languages with HTTP 422. Missing
provider configuration returns HTTP 503, upstream rate limits return HTTP 429,
and other provider failures return HTTP 502.

Students can read or update their preferred response language through
`GET/PUT /api/multilingual/preference`. The preference is stored in a separate
`student_language_preferences` SQLite table, defaults to English when no row
exists, and is restricted to the authenticated Student. The auth and
attendance models and endpoints are unchanged.

For `/api/academic/questions`, the API authenticates a Student, detects the
question's language, translates supported non-English questions into English,
and passes the translated query and original material filters to the Academic
Assistance Agent. That agent performs its existing retrieval-grounded answer
generation. The multilingual agent translates the generated answer to the
Student's saved preference and returns source references separately, together
with detected and response language codes. If the question's language cannot
be identified as English, Kannada, or Hindi, processing stops with an explicit
unsupported-language response. Translation prompts require preserving meaning,
names, numbers, formatting, and citations; actual translation remains model
generated, not hardcoded.

`POST /api/multilingual/detect` and `/api/multilingual/translate` require an
authenticated user. Preference routes and multilingual academic questions
require a Student role. The shared AI adapter exposes detection and translation
methods alongside the Academic Assistance Agent's embedding, answer, and quiz
operations.

## 4.5 Autonomous Classroom Agent

The classroom agent is exposed through `/api/classroom`. Faculty/Admin schedule
sessions with an explicit timezone-aware start and end. Session state is
derived as scheduled, active, awaiting completion, or completed; Students can
interact only inside the scheduled interval and before explicit completion.
Faculty/Admin can assign materials before the scheduled start, generate
session quizzes, review reports, and explicitly complete sessions.
They can update the title or schedule only before the session starts; the
subject/class association is immutable so roster access remains stable.

The current academic material model has no separate approval workflow. By
policy, a PDF uploaded through the authenticated Faculty/Admin-only academic
upload endpoint is approved for classroom use. Classroom assignment accepts
only existing indexed materials; Students cannot assign or access material IDs
outside the session's assignment list. Original PDF bytes are not retained, as
documented in the Academic Assistance section.

Classroom eligibility reuses `StudentEnrollment` from the Attendance
Management Agent: a Student must be enrolled in the session's subject and
class. This roster also supplies the report denominator, including Students
with no classroom interactions. Classroom participation reports do not count
QR attendance records; QR marking remains an independent attendance workflow.

The Autonomous Classroom Agent composes existing agents rather than duplicating
their model behavior:

1. It passes session-assigned material IDs to the Academic Assistance Agent,
   which retrieves ChromaDB excerpts and generates grounded structured lessons,
   questions, and MCQs.
2. It uses the Multilingual Agent to normalize lesson topics and Student
   questions, then translates lesson fields, quiz content, and explanations to
   the Student's stored preferred language.
3. It records student lesson requests, questions, quiz attempts, and scores in
   SQLite. Session reports summarize per-Student activity and quiz outcomes.

Quiz answer keys remain hidden from quiz listing responses. Submissions are
validated against the quiz's question IDs, scored server-side, and stored as
attempt and answer records. Students can participate only while the session is
active; Faculty/Admin create quizzes and can read reports.

When Faculty/Admin complete a session, one in-app `DepartmentNotification` is
created for each active Admin account in the same SQLite transaction as the
completion timestamp. `GET /api/classroom/notifications` and the read action
are Admin-only and scope records to the current Admin. A unique constraint
prevents duplicate notifications per session/Admin. If no active Admin
recipient exists, completion returns HTTP 503 without closing the session.

## 5. Data and integration boundaries

- **SQLite:** authoritative operational records for the initial version.
  Foreign-key enforcement is enabled; repository access should be isolated
  from agent logic to allow later database migration.
- **ChromaDB:** derived academic retrieval index. SQLite material records
  contain uploader and source metadata; uploaded PDF bytes are not retained.
- **Language preferences:** SQLite stores Student language preferences
  separately from authentication data. English is the default; supported
  values are constrained to `en`, `kn`, and `hi`.
- **Classroom:** SQLite stores scheduled sessions, material assignments,
  generated quiz answer keys, Student attempts/answers, activity events, and
  per-Admin completion notifications. The existing attendance enrollment
  roster gates participation.
- **RAG:** academic answers use retrieved study-material chunks and include
  traceable page references. Supported-language questions are normalized to
  English before retrieval; generated answers are translated to the Student's
  preferred language. The configurable provider uses OpenAI-compatible
  embeddings and chat completions for both academic and language operations.
- **Scikit-learn:** use only for defined, testable prediction/classification
  tasks; do not use it as a substitute for a workflow agent.
- **Secrets and personal data:** load configuration from environment variables;
  never commit credentials or sensitive student data. Define authorization,
  retention, and audit requirements before real attendance or student records
  are connected.

## 6. Current backend baseline

- `backend/requirements.txt` lists API, authentication, orchestration,
  persistence, ML, retrieval, PDF processing, AI provider, and test dependencies.
- `backend/app/core/` contains environment settings, SQLite engine/session
  setup, bcrypt password hashing, and JWT helpers.
- `backend/app/models/` defines Student, Faculty, and Admin role models,
  attendance records, study materials, quizzes, quiz attempts, and Student
  language preferences, classroom sessions, activities, classroom quizzes,
  quiz results, and department notifications.
- `backend/app/api/` contains registration, login, current-user, and reusable
  role authorization endpoints/dependencies with Pydantic contracts.
- `backend/app/agents/attendance.py` handles enrollment, QR session creation,
  attendance submission, session records, and attendance summaries.
- Attendance persistence uses `StudentEnrollment`, `AttendanceSession`, and
  `AttendanceRecord` tables in SQLite.
- `backend/app/agents/academic.py` coordinates material ingestion, grounded
  questions, quiz generation, ownership checks, and scoring.
- `backend/app/agents/multilingual.py` detects and translates supported
  languages, stores Student preferences, and composes multilingual academic
  questions with the Academic Assistance Agent.
- `backend/app/agents/classroom.py` schedules sessions, enforces enrollment
  and active-window checks, assigns approved materials, composes academic and
  multilingual workflows, scores quiz attempts, builds reports, and notifies
  Admin accounts on completion.
- `backend/app/agents/coordinator.py` routes validated tasks with LangGraph,
  applies role policy, composes multi-agent workflows through existing agents,
  returns structured results, and records task execution metadata.
- `backend/app/services/academic_ai.py` provides the shared configurable
  embeddings, chat completion, language detection, and translation adapter.
- `backend/app/services/academic_documents.py` validates/extracts PDF text and
  creates page-aware chunks; `backend/app/repositories/academic_vectors.py`
  manages embeddings and persistent ChromaDB retrieval.
- `backend/app/models/academic.py` stores material metadata, quizzes, and
  attempts in SQLite. ChromaDB stores the derived retrieval index.
- `backend/app/models/multilingual.py` stores per-Student response language
  preferences without altering existing authentication fields.
- `backend/app/models/classroom.py` persists session schedules, assigned
  materials, participation events, quiz questions/attempts/answers, and
  coordinator notifications.
- `backend/app/models/coordinator.py` persists per-user execution logs without
  storing request text or generated responses.
- `backend/tests/` covers authentication, role guards, QR attendance, expiry,
  duplicate submissions, reports, PDF ingestion, grounded Q&A, provider
  configuration, quiz ownership/scoring, supported-language detection,
  translation, preference authorization, multilingual academic flow, classroom
  schedules, enrollment checks, lessons, quizzes, activity reports, completion,
  and Admin notifications.
- `backend/tests/test_coordinator.py` covers per-task routing, multilingual and
  classroom compositions, attendance reporting, completion/report aggregation,
  execution history, role enforcement, and failed-task logging.
- `frontend/package.json` defines Vite development, production build, preview,
  and TypeScript check scripts. The frontend remains unchanged during this
  phase.
- `README.md` documents backend and frontend environment setup.

## 7. Suggested implementation phases

1. Confirm this architecture, technology choices, and agent responsibilities.
2. Define domain entities, roles/permissions, API contracts, and persistence
   rules.
3. Implement backend configuration, SQLite models/repositories, and API tests.
4. Implement each agent independently with real integrations and focused tests.
5. Evaluate RAG, translation, and classroom quality; add privacy, retention,
   and audit controls.
6. Build the React workflows against the implemented API contracts.
7. Run end-to-end tests and deployment preparation.

Future phases should begin only after the architecture and scope are approved.
