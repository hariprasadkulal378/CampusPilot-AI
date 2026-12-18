# CampusPilot AI

**Project title:** Collaborative Multi-Agent System for Smart Campus and
Autonomous Classroom Management

CampusPilot AI is a college mini project planned around five cooperating agents:
Attendance Management, Multilingual Communication, Academic Assistance,
Autonomous Classroom, and a Central Coordinator. The backend implements
SQLite-backed authentication, all four domain agents, and the LangGraph Central
Coordinator.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the component boundaries, data
flows, and suggested implementation phases.

## Technology

- Frontend: React, TypeScript, and Vite
- Backend: Python and FastAPI
- Relational data: SQLite with SQLAlchemy
- Authentication: bcrypt password hashing and JWT bearer tokens
- Attendance: expiring QR tokens and roster-based reports
- Academic assistance: PDF ingestion, ChromaDB retrieval, and configurable
  OpenAI-compatible or Google Gemini embeddings and chat generation
- Multilingual communication: provider-backed language detection and
  meaning-preserving translation for English, Kannada, and Hindi
- Autonomous classroom: scheduled sessions, approved materials, grounded
  lessons and Q&A, interactive quizzes, participation reports, and Admin
  notifications
- Agent orchestration: LangGraph-based central coordinator
- Machine learning: Scikit-learn (planned)
- Retrieval: ChromaDB

## Requirements

- Python 3.11 or newer
- Node.js 20.19+ or 22.12+
- npm

## Local setup

### Backend

From the repository root in PowerShell, switch into `backend`, create a
virtual environment, and install backend dependencies. For a fresh checkout,
copy the example configuration and generate a local JWT secret:

```powershell
Set-Location backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
$secret = python -c "import secrets; print(secrets.token_urlsafe(48))"
(Get-Content .env) -replace '^JWT_SECRET_KEY=.*$', "JWT_SECRET_KEY=$secret" |
  Set-Content .env
```

Edit `backend\.env` to select and configure one AI provider for academic,
multilingual, and classroom workflows:

- OpenAI-compatible: set `ACADEMIC_AI_PROVIDER=openai` and `OPENAI_API_KEY`.
- Google Gemini: set `ACADEMIC_AI_PROVIDER=gemini` and `GEMINI_API_KEY`.

The Gemini defaults are `GEMINI_CHAT_MODEL=gemini-3.8-flash` and
`GEMINI_EMBEDDING_MODEL=gemini-embedding-001`. Gemini uses 768-dimensional,
normalized embeddings with `RETRIEVAL_DOCUMENT` for PDF chunks and
`RETRIEVAL_QUERY` for searches. Keep the chosen provider and embedding model
consistent; switching models requires re-uploading materials so they are
re-indexed in that model's ChromaDB collection.

Keep provider keys only in `backend\.env`; never put them in frontend code or
commit `.env`. The optional OpenAI-compatible base URL, provider models,
ChromaDB location, PDF limits, chunking, and retrieval settings are also
configurable there. See `backend\.env.example` for all options and defaults.
AI keys are optional when starting the backend, but academic upload, question,
and quiz generation as well as multilingual detection/translation and
classroom lessons, questions, and quizzes return HTTP 503 until a provider is
configured. Provider rate limits are surfaced as HTTP 429; other upstream
failures are reported rather than replaced with mock responses.
Language detection and translation use the selected provider key and chat
model; no separate multilingual service or API key is required.

Start the backend from `backend`:

```powershell
python -m uvicorn app.main:app --reload
```

The generated JWT secret is local configuration; do not commit `backend\.env`.
The example file leaves the key empty intentionally, and the API refuses to
start until a secret of at least 32 characters is configured.

The API starts at `http://127.0.0.1:8000`. Verify the setup at
`http://127.0.0.1:8000/health`; FastAPI's generated API documentation is at
`http://127.0.0.1:8000/docs`.

### Authentication API

- `POST /api/auth/register` — create a Student account. The request accepts
  `name`, `email`, and `password`; role selection is intentionally not public.
- `POST /api/auth/login` — exchange email and password for a bearer access
  token.
- `GET /api/auth/me` — return the authenticated account. Send the token in
  `Authorization: Bearer <token>`.

Faculty and Admin accounts must be provisioned through a trusted process;
public registration cannot grant elevated privileges. Use a bearer token from `POST /api/auth/login` with the attendance, academic,
and multilingual endpoints below.

### Attendance API

All attendance routes require authentication. The endpoints enforce roles:

| Method and path | Allowed role | Purpose |
| --- | --- | --- |
| `POST /api/attendance/enrollments` | Faculty, Admin | Add a Student to a subject/class roster |
| `POST /api/attendance/sessions` | Faculty, Admin | Create a session and receive its QR image as a PNG data URI |
| `POST /api/attendance/mark` | Student | Submit the QR token for the authenticated Student |
| `GET /api/attendance/sessions/{session_id}/records` | Faculty, Admin | View records for a session |
| `GET /api/attendance/reports?subject=...&class_name=...` | Faculty, Admin | View percentages for every enrolled Student, including zero attendance |
| `GET /api/attendance/me` | Student | View personal history and subject/class percentages |

Attendance sessions default to a five-minute QR lifetime; Faculty/Admin can set
1–60 minutes. The random QR token is stored only as a SHA-256 hash and checked
for expiry on every submission. Attendance percentages use completed
(expired) sessions created after a Student's enrollment time, so an active
session is not prematurely counted as an absence.

#### Test a Faculty and Student flow

1. Start the backend and register a Student through
   `POST /api/auth/register`. Keep the returned Student `id`.
2. Public registration intentionally cannot create Faculty accounts. To
   provision a local test Faculty account, open a second PowerShell terminal,
   change to `backend`, activate the environment, and run:

   ```powershell
   Set-Location backend
   .\.venv\Scripts\Activate.ps1
   python -c "from getpass import getpass; from app.core.database import SessionLocal; from app.core.security import hash_password; from app.models.user import Faculty; db=SessionLocal(); db.add(Faculty(name='Demo Faculty', email=input('Faculty email: ').strip().lower(), password_hash=hash_password(getpass('Faculty password: ')))); db.commit(); db.close()"
   ```

3. In `/docs`, log in the Faculty and Student separately at
   `POST /api/auth/login`; use each bearer token with its role's requests.
   As Faculty, enroll the Student at `POST /api/attendance/enrollments`, then
   create a session at `POST /api/attendance/sessions`.
4. Decode the returned `qr_code_data_uri` to a temporary PNG, paste the
   complete data URI when prompted, then open the PNG and scan it:

   ```powershell
   python -c "from base64 import b64decode; from pathlib import Path; import tempfile; data=input('Paste QR data URI: '); Path(tempfile.gettempdir(),'attendance-qr.png').write_bytes(b64decode(data.split(',',1)[1]))"
   Start-Process "$env:TEMP\attendance-qr.png"
   ```

   Submit the scanned token as `{"qr_token":"..."}` to
   `POST /api/attendance/mark` using the Student token. A second submission
   receives `409`; an expired token receives `400`.
5. View the Student's history with `GET /api/attendance/me` and the class report
   with `GET /api/attendance/reports?subject=...&class_name=...` as Faculty.

### Academic Assistance API

The Academic Assistance Agent accepts text-based PDFs and grounds its answers
and generated quizzes in indexed study materials. The original PDF is not
retained; extracted text chunks and source metadata are stored in ChromaDB.
Scanned-image OCR is not supported. The default upload limit is 10 MiB and 500
pages (both configurable within validated bounds).

| Method and path | Allowed role | Purpose |
| --- | --- | --- |
| `POST /api/academic/materials` | Faculty, Admin | Validate a PDF, extract and chunk text, create embeddings, and index it |
| `GET /api/academic/materials` | Any authenticated user | List indexed study materials |
| `POST /api/academic/questions` | Student | Ask a question; optionally specify material IDs or request simple English |
| `POST /api/academic/quizzes` | Student | Generate a multiple-choice practice quiz from a material |
| `GET /api/academic/quizzes/{quiz_id}` | Student | Retrieve a quiz without its answer key |
| `POST /api/academic/quizzes/{quiz_id}/submit` | Student | Submit answers and receive a scored attempt and explanations |

Use the interactive API docs at `/docs` to upload `multipart/form-data` with
the `file` field, then try a question with `{"question":"...","simple_english":true}`.
Question responses include source material IDs, filenames, pages, and chunk
indices, detected question language, and response language. For questions in
Kannada or Hindi, the backend detects and translates the query to English for
retrieval and answer generation, then translates the grounded answer into the
Student's saved preferred language. Source references remain separate from the
translated answer. If no relevant excerpt is retrieved, the API reports that
rather than returning a fabricated answer. Generated quiz answers are withheld
until submission; attempts and scores are stored in SQLite.

### Multilingual Communication API

These endpoints require a bearer token. Language detection and text translation
support English (`en`), Kannada (`kn`), and Hindi (`hi`) and use the configured
AI provider. Unsupported languages are reported by detection and rejected for
translation rather than silently treated as a supported language.

| Method and path | Allowed role | Purpose |
| --- | --- | --- |
| `POST /api/multilingual/detect` | Any authenticated user | Detect a supported language or report `other` |
| `POST /api/multilingual/translate` | Any authenticated user | Detect source language and translate to a requested supported language |
| `GET /api/multilingual/preference` | Student | Read the saved response language (defaults to English) |
| `PUT /api/multilingual/preference` | Student | Save a preferred language (`{"preferred_language":"kn"}`) |

Preference data is stored separately from account credentials. Setting a
preference does not change authentication, registration, or attendance.
Unsupported-language detection is a successful detection result with
`supported: false`; translation and academic questions in unsupported
languages return HTTP 422. Missing AI configuration returns HTTP 503 and
provider errors return HTTP 502.

### Autonomous Classroom API

Only Faculty/Admin can schedule and manage classroom sessions. Student
participation requires an existing attendance enrollment matching the
session's subject and class. Faculty/Admin-uploaded academic materials are
considered approved and can be assigned before the session starts; Students
cannot change assignments or access unassigned materials through classroom
workflows.

| Method and path | Allowed role | Purpose |
| --- | --- | --- |
| `POST /api/classroom/sessions` | Faculty, Admin | Schedule a session using timezone-aware start/end timestamps |
| `PATCH /api/classroom/sessions/{session_id}` | Faculty, Admin | Update title or schedule before the session starts |
| `GET /api/classroom/sessions` | Any authenticated user | List all sessions for staff or enrolled sessions for a Student |
| `GET /api/classroom/sessions/{session_id}` | Any authenticated user | Get a session; Students must be enrolled |
| `POST /api/classroom/sessions/{session_id}/materials` | Faculty, Admin | Assign approved academic material IDs before the scheduled start |
| `POST /api/classroom/sessions/{session_id}/lessons` | Enrolled Student, during session | Generate a structured lesson from assigned material, translated to the Student's preferred language |
| `POST /api/classroom/sessions/{session_id}/questions` | Enrolled Student, during session | Ask grounded questions in English, Kannada, or Hindi |
| `POST /api/classroom/sessions/{session_id}/quizzes` | Faculty, Admin | Generate an MCQ quiz from the session's assigned material |
| `GET /api/classroom/sessions/{session_id}/quizzes` | Enrolled Student | List quizzes without answer keys, translated to the Student's preference |
| `POST /api/classroom/sessions/{session_id}/quizzes/{quiz_id}/attempts` | Enrolled Student, during session | Submit answers and receive a persisted score and explanations |
| `GET /api/classroom/sessions/{session_id}/report` | Faculty, Admin | View enrolled roster activity and quiz performance |
| `POST /api/classroom/sessions/{session_id}/complete` | Faculty, Admin | Complete the session and notify all active Admin accounts |
| `GET /api/classroom/notifications` | Admin | Read department coordinator notifications |
| `PUT /api/classroom/notifications/{notification_id}/read` | Admin | Mark an owned notification as read |

Session status is derived from its schedule and completion time. Student lessons,
questions, and quiz attempts are accepted only from scheduled start (inclusive)
to scheduled end (exclusive), and not after Faculty/Admin completes the session.
Faculty/Admin can update a title or reschedule only before the session starts.
Completion creates one in-app notification per active Admin; repeating the
completion request does not create duplicates. If there is no active Admin to
receive the coordinator notification, completion returns HTTP 503 and leaves
the session incomplete.

The classroom agent uses the attendance enrollment roster for access control;
it does not create a separate QR attendance flow. Session reports measure
classroom activity and quiz results, not QR attendance. Activities, quiz
attempts, scores, material assignments, session records, and notifications are
persisted in SQLite. Lesson, Q&A, and quiz generation use the configured
academic AI provider and ChromaDB study-material index. Missing AI
configuration returns HTTP 503; no classroom AI responses are hardcoded.

#### Complete classroom workflow

1. Provision Faculty/Admin accounts and register Students. Enroll each
   participant for the subject/class using `POST /api/attendance/enrollments`.
2. As Faculty/Admin, schedule a session through `POST /api/classroom/sessions`.
   Include timezone offsets in both timestamps, for example
   `2030-05-01T10:00:00+05:30`.
3. Upload study PDFs through `POST /api/academic/materials` as Faculty/Admin.
   Those staff-uploaded materials are approved for use. Assign their returned
   IDs to the future classroom session with
   `POST /api/classroom/sessions/{session_id}/materials`.
4. Students list sessions with `GET /api/classroom/sessions`; only sessions
   matching their attendance enrollment are listed. Students can set their
   output language through `PUT /api/multilingual/preference`.
5. During the scheduled window, Students can request a structured lesson,
   ask questions in English/Kannada/Hindi, and take Faculty/Admin-generated
   quizzes. Quiz answer keys are withheld until a submission is scored.
6. Faculty/Admin review `GET /api/classroom/sessions/{session_id}/report`,
   then explicitly complete the session. Active Admin accounts receive an
   in-app notification and can read/mark it through `/api/classroom/notifications`.

### Central Multi-Agent Coordinator API

The authenticated `POST /api/coordinator/execute` endpoint accepts a
task-discriminated request and dispatches it to the existing domain agents.
Supported tasks:

| Task | Allowed role | Workflow |
| --- | --- | --- |
| `academic_question` | Student | Multilingual handling followed by grounded Academic Assistance |
| `classroom_lesson` | Enrolled Student | Classroom lesson workflow with academic retrieval and translation |
| `classroom_quiz_generate` | Faculty, Admin | Generate and persist a quiz from assigned classroom materials |
| `classroom_quiz_evaluate` | Enrolled Student | Evaluate and persist answers, translating explanations to preference |
| `attendance_report` | Faculty, Admin | Return the existing subject/class attendance report |
| `classroom_complete_and_report` | Faculty, Admin | Complete the session, notify Admins, and return its report |

Example request:

```json
{
  "task": "academic_question",
  "question": "How does energy transfer?",
  "material_ids": ["material-id"],
  "simple_english": true
}
```

Successful responses include an `execution_id`, the selected agents, and the
structured result. Existing role, enrollment, session-window, material, and
provider checks remain enforced by the agents. Agent failures return an
appropriate HTTP status with the execution ID; missing AI or storage
configuration is not replaced with mock output.

`GET /api/coordinator/executions` returns the authenticated user's own
execution history. Logs record task type, selected agents, status, timestamps,
and a sanitized error category; they do not retain question text, submitted
answers, or generated content. Optional `limit` and `offset` parameters support
pagination.

### Frontend

The React frontend provides role-based Student, Faculty, and Admin workspaces
connected to the existing FastAPI endpoints. In a second PowerShell terminal:

```powershell
Set-Location frontend
npm ci
Copy-Item .env.example .env
npm run dev
```

Open the local URL printed by Vite. The development server proxies `/api` and
`/health` to `http://127.0.0.1:8000` by default. If the backend runs elsewhere,
set `CAMPUSPILOT_BACKEND_URL` in `frontend\.env`. For a deployed frontend,
`VITE_API_BASE_URL` can point to the API base URL (with or without the `/api`
suffix); configure a same-origin reverse proxy or backend CORS policy for
cross-origin deployments.

The UI includes Student attendance history and token entry, grounded academic
questions and practice quizzes, language preferences, classroom participation,
and agent coordination. Faculty can create QR attendance sessions, enroll
Students, view reports, upload PDFs, schedule classrooms, assign materials,
generate classroom quizzes, and review reports. Admins can view available
reports and classroom completion notifications.

Known backend limitations are shown in the relevant screens rather than
simulated: public self-registration creates Students only, so Faculty/Admin
accounts require trusted provisioning; the existing classroom lesson endpoint
is restricted to enrolled Students; and there is no endpoint for historical
personal classroom participation reports. AI-dependent workflows return the
backend's configuration error until an AI provider is configured in
`backend\.env`. Attendance can be marked by entering the token decoded from a
displayed QR code; the frontend does not use a device camera to scan QR codes.

## Useful commands

Run from the relevant directory:

| Directory | Command | Purpose |
| --- | --- | --- |
| `frontend/` | `npm run dev` | Start the Vite development server |
| `frontend/` | `npm run build` | Type-check and create a production build |
| `frontend/` | `npm run typecheck` | Run the TypeScript project check |
| `backend/` | `python -m pytest tests` | Run backend tests |

## Development status

Authentication, attendance workflows, Academic Assistance, Multilingual
Communication, Autonomous Classroom, and the LangGraph Central Coordinator are
implemented. AI operations use configured model integrations; no mock AI
answers or translations are used in production. The Phase 8 frontend is
integrated with the existing backend routes; unavailable backend capabilities
are described above. See
[ARCHITECTURE.md](./ARCHITECTURE.md) for details.
