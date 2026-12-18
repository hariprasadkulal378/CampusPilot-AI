import { useEffect, useMemo, useState, type FormEvent } from "react";

import { ApiError, api } from "../api/client";
import {
  EmptyState,
  ErrorCallout,
  formatDate,
  PageHeader,
  Panel,
  StatusPill,
} from "../components/ui";
import type {
  ClassroomQuiz,
  ClassroomSession,
  CoordinatorExecution,
  CoordinatorExecutionLog,
  StudyMaterial,
  User,
} from "../types/api";

type TaskName =
  | "academic_question"
  | "classroom_lesson"
  | "classroom_quiz_generate"
  | "classroom_quiz_evaluate"
  | "attendance_report"
  | "classroom_complete_and_report";

const agentCards = [
  { name: "Attendance Management Agent", key: "attendance", detail: "Roster-based QR attendance and subject reports." },
  { name: "Academic Assistance Agent", key: "academic", detail: "Grounded retrieval, explanations and study quizzes." },
  { name: "Multilingual Communication Agent", key: "multilingual", detail: "Provider-backed English, Kannada and Hindi workflows." },
  { name: "Autonomous Classroom Agent", key: "classroom", detail: "Session lessons, classroom quizzes and participation reports." },
  { name: "Central Multi-Agent Coordinator", key: "coordinator", detail: "LangGraph routing and structured execution results." },
];

export function CoordinatorPage({
  user,
  token,
  notify,
}: {
  user: User;
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const isStudent = user.role === "student";
  const [task, setTask] = useState<TaskName>(isStudent ? "academic_question" : "attendance_report");
  const [sessions, setSessions] = useState<ClassroomSession[]>([]);
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [logs, setLogs] = useState<CoordinatorExecutionLog[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [sessionId, setSessionId] = useState("");
  const [quizId, setQuizId] = useState("");
  const [quizzes, setQuizzes] = useState<ClassroomQuiz[]>([]);
  const [selectedQuizId, setSelectedQuizId] = useState("");
  const [answerSelections, setAnswerSelections] = useState<Record<number, number>>({});
  const [question, setQuestion] = useState("");
  const [topic, setTopic] = useState("");
  const [subject, setSubject] = useState("");
  const [className, setClassName] = useState("");
  const [questionCount, setQuestionCount] = useState(5);
  const [materialIds, setMaterialIds] = useState<string[]>([]);
  const [execution, setExecution] = useState<CoordinatorExecution | null>(null);
  const [failure, setFailure] = useState<{ message: string; executionId?: string } | null>(null);

  const selectedQuiz = useMemo(
    () => quizzes.find((item) => String(item.id) === selectedQuizId) ?? null,
    [quizzes, selectedQuizId],
  );

  async function loadData() {
    setLoading(true);
    try {
      const [sessionResponse, materialResponse, logResponse] = await Promise.all([
        api.get<{ sessions: ClassroomSession[] }>("/classroom/sessions", token),
        api.get<StudyMaterial[]>("/academic/materials", token),
        api.get<{ executions: CoordinatorExecutionLog[] }>("/coordinator/executions", token),
      ]);
      setSessions(sessionResponse.sessions);
      setMaterials(materialResponse);
      setLogs(logResponse.executions);
      setSessionId((current) => current || String(sessionResponse.sessions[0]?.id ?? ""));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load coordinator context.", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadData();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  useEffect(() => {
    if (task !== "classroom_quiz_evaluate" || !sessionId) {
      setQuizzes([]);
      setSelectedQuizId("");
      return;
    }
    let active = true;
    api.get<{ quizzes: ClassroomQuiz[] }>(`/classroom/sessions/${sessionId}/quizzes`, token)
      .then((response) => {
        if (!active) return;
        setQuizzes(response.quizzes);
        setSelectedQuizId(String(response.quizzes[0]?.id ?? ""));
        setAnswerSelections({});
      })
      .catch((error: unknown) => {
        if (active) notify(error instanceof Error ? error.message : "Could not load quizzes.", "error");
      });
    return () => {
      active = false;
    };
  }, [task, sessionId, token, notify]);

  async function execute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const body: Record<string, unknown> = { task };
    if (task === "academic_question") {
      body.question = question.trim();
      if (materialIds.length > 0) body.material_ids = materialIds;
    } else if (task === "classroom_lesson") {
      body.session_id = Number(sessionId);
      body.topic = topic.trim();
    } else if (task === "classroom_quiz_generate") {
      body.session_id = Number(sessionId);
      body.question_count = questionCount;
    } else if (task === "classroom_quiz_evaluate") {
      if (!selectedQuiz) {
        notify("Select a classroom quiz first.", "error");
        return;
      }
      body.session_id = Number(sessionId);
      body.quiz_id = Number(quizId || selectedQuizId);
      body.answers = selectedQuiz.questions.map((item) => ({
        question_id: item.id,
        selected_option: answerSelections[item.id] ?? null,
      }));
    } else if (task === "attendance_report") {
      body.subject = subject.trim();
      body.class_name = className.trim();
    } else {
      body.session_id = Number(sessionId);
    }

    setBusy(true);
    setExecution(null);
    setFailure(null);
    try {
      const result = await api.post<CoordinatorExecution>("/coordinator/execute", body, token);
      setExecution(result);
      notify("Coordinator task completed.", "success");
      await loadLogs();
    } catch (error) {
      const apiError = error instanceof ApiError ? error : null;
      const payload = apiError?.payload as { detail?: { execution_id?: string } } | undefined;
      setFailure({
        message: error instanceof Error ? error.message : "Coordinator task failed.",
        executionId: payload?.detail?.execution_id,
      });
      await loadLogs();
    } finally {
      setBusy(false);
    }
  }

  async function loadLogs() {
    try {
      const response = await api.get<{ executions: CoordinatorExecutionLog[] }>("/coordinator/executions", token);
      setLogs(response.executions);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not refresh execution history.", "error");
    }
  }

  function toggleMaterial(id: string) {
    setMaterialIds((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id]);
  }

  const taskOptions: { value: TaskName; label: string }[] = isStudent
    ? [
        { value: "academic_question", label: "Multilingual academic question" },
        { value: "classroom_lesson", label: "Classroom lesson generation" },
        { value: "classroom_quiz_evaluate", label: "Classroom quiz evaluation" },
      ]
    : [
        { value: "attendance_report", label: "Attendance report" },
        { value: "classroom_quiz_generate", label: "Classroom quiz generation" },
        { value: "classroom_complete_and_report", label: "Complete session and report" },
      ];

  return (
    <>
      <PageHeader
        eyebrow="LANGGRAPH ORCHESTRATION"
        title="Central multi-agent coordinator"
        description="Route a real campus task through the existing authenticated agent workflows."
        action={<button className="button button-secondary" disabled={loading} onClick={() => void loadData()} type="button">Refresh agents and history</button>}
      />
      <div className="agent-card-grid">
        {agentCards.map((agent) => (
          <article className="agent-card" key={agent.key}>
            <span className={agent.key === "coordinator" ? "agent-card-mark coordinator-mark" : "agent-card-mark"}>{agent.key.slice(0, 2).toUpperCase()}</span>
            <strong>{agent.name}</strong>
            <p>{agent.detail}</p>
            <span className="agent-route-label">{agent.key === "coordinator" ? "Orchestrates workflows" : "Connected agent"}</span>
          </article>
        ))}
      </div>

      <div className="content-grid">
        <Panel title="Run a coordinated task" description="Only actions allowed for your authenticated role are available.">
          <form className="form-stack" onSubmit={execute}>
            <label className="field">
              <span>Task</span>
              <select onChange={(event) => {
                setTask(event.target.value as TaskName);
                setExecution(null);
                setFailure(null);
              }} value={task}>
                {taskOptions.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
              </select>
            </label>

            {task === "academic_question" ? (
              <>
                <label className="field"><span>Academic question</span><textarea maxLength={2000} minLength={3} onChange={(event) => setQuestion(event.target.value)} required rows={3} value={question} /></label>
                <div className="field">
                  <span>Limit retrieval to selected material (optional)</span>
                  {materials.length === 0 ? <small className="field-help">No indexed materials are available.</small> : null}
                  <div className="material-check-list">
                    {materials.map((material) => <label className="check-row" key={material.id}><input checked={materialIds.includes(material.id)} onChange={() => toggleMaterial(material.id)} type="checkbox" /><span><strong>{material.filename}</strong><small>{material.page_count} pages</small></span></label>)}
                  </div>
                </div>
              </>
            ) : null}

            {task === "classroom_lesson" ? (
              <>
                <SessionField sessions={sessions} value={sessionId} onChange={setSessionId} />
                <label className="field"><span>Lesson topic</span><input maxLength={200} minLength={2} onChange={(event) => setTopic(event.target.value)} required value={topic} /></label>
              </>
            ) : null}

            {task === "classroom_quiz_generate" ? (
              <>
                <SessionField sessions={sessions} value={sessionId} onChange={setSessionId} />
                <label className="field"><span>Question count</span><input max={10} min={1} onChange={(event) => setQuestionCount(Number(event.target.value))} type="number" value={questionCount} /></label>
              </>
            ) : null}

            {task === "classroom_quiz_evaluate" ? (
              <>
                <SessionField sessions={sessions} value={sessionId} onChange={(value) => { setSessionId(value); setQuizId(""); }} />
                <label className="field"><span>Classroom quiz</span><select onChange={(event) => { setSelectedQuizId(event.target.value); setQuizId(event.target.value); setAnswerSelections({}); }} required value={selectedQuizId}><option value="">Select a quiz</option>{quizzes.map((quiz) => <option key={quiz.id} value={quiz.id}>{quiz.title}</option>)}</select></label>
                {selectedQuiz?.questions.map((item) => (
                  <fieldset className="quiz-question" key={item.id}>
                    <legend>{item.position}. {item.question}</legend>
                    {item.options.map((option, index) => <label className="option-row" key={`${item.id}-${index}`}><input checked={answerSelections[item.id] === index} name={`coordinator-${item.id}`} onChange={() => setAnswerSelections((current) => ({ ...current, [item.id]: index }))} type="radio" /><span>{option}</span></label>)}
                  </fieldset>
                ))}
              </>
            ) : null}

            {task === "attendance_report" ? (
              <>
                <label className="field"><span>Subject</span><input maxLength={120} required onChange={(event) => setSubject(event.target.value)} value={subject} /></label>
                <label className="field"><span>Class</span><input maxLength={120} required onChange={(event) => setClassName(event.target.value)} value={className} /></label>
              </>
            ) : null}

            {task === "classroom_complete_and_report" ? <SessionField sessions={sessions} value={sessionId} onChange={setSessionId} /> : null}

            <button className="button button-primary" disabled={busy || loading || (task === "classroom_quiz_evaluate" && !selectedQuiz)} type="submit">
              {busy ? "Routing task…" : "Execute coordinated task"}
            </button>
          </form>
        </Panel>

        <Panel title="Execution result" description="Results are returned by the selected backend agents.">
          {failure ? (
            <ErrorCallout>
              <strong>{failure.message}</strong>
              {failure.executionId ? <span className="error-execution-id">Execution ID: {failure.executionId}</span> : null}
            </ErrorCallout>
          ) : null}
          {execution ? (
            <div className="execution-result">
              <div className="execution-meta">
                <StatusPill status={execution.status} />
                <span>Execution {execution.execution_id}</span>
              </div>
              <div className="agent-chip-list">{execution.selected_agents.map((agent) => <span className="agent-chip" key={agent}>{agent}</span>)}</div>
              <p className="field-help">Started {formatDate(execution.started_at)} · completed {formatDate(execution.completed_at)}</p>
              <pre className="result-json">{JSON.stringify(execution.result, null, 2)}</pre>
            </div>
          ) : null}
          {!execution && !failure ? <EmptyState title="No task executed yet" description="Choose a workflow and run it to see agent selection and structured results." /> : null}
        </Panel>
      </div>

      <Panel
        title="Your execution history"
        description="Only this account's task metadata is returned by the backend."
        className="spaced-panel"
        action={<button className="button button-secondary button-small" disabled={busy} onClick={() => void loadLogs()} type="button">Refresh history</button>}
      >
        {loading ? <div className="skeleton-line" /> : null}
        {!loading && logs.length === 0 ? <EmptyState title="No executions recorded" description="Successful and failed authorized tasks will appear here." /> : null}
        {logs.length > 0 ? (
          <div className="table-scroll">
            <table><thead><tr><th>Task</th><th>Selected agents</th><th>Status</th><th>Started</th><th>Error category</th></tr></thead>
              <tbody>{logs.map((log) => <tr key={log.execution_id}><td><strong>{log.task.replaceAll("_", " ")}</strong><small className="table-subtext">{log.execution_id}</small></td><td>{log.selected_agents.join(" → ")}</td><td><StatusPill status={log.status} /></td><td>{formatDate(log.started_at)}</td><td>{log.error_code ?? "—"}</td></tr>)}</tbody>
            </table>
          </div>
        ) : null}
      </Panel>
    </>
  );
}

function SessionField({
  sessions,
  value,
  onChange,
}: {
  sessions: ClassroomSession[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <label className="field">
      <span>Classroom session</span>
      <select onChange={(event) => onChange(event.target.value)} required value={value}>
        <option value="">Select a session</option>
        {sessions.map((session) => <option key={session.id} value={session.id}>{session.title} · {session.subject}/{session.class_name} · {session.status}</option>)}
      </select>
    </label>
  );
}
