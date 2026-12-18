import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api } from "../api/client";
import {
  EmptyState,
  ErrorCallout,
  formatDate,
  formatPercent,
  PageHeader,
  Panel,
  StatusPill,
} from "../components/ui";
import type {
  ClassroomLesson,
  ClassroomQuiz,
  ClassroomQuizAttempt,
  ClassroomReport,
  ClassroomSession,
  StudyMaterial,
  User,
} from "../types/api";

export function ClassroomPage({
  user,
  token,
  notify,
}: {
  user: User;
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [sessions, setSessions] = useState<ClassroomSession[]>([]);
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [createTitle, setCreateTitle] = useState("");
  const [createSubject, setCreateSubject] = useState("");
  const [createClass, setCreateClass] = useState("");
  const [createStart, setCreateStart] = useState("");
  const [createEnd, setCreateEnd] = useState("");
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<string[]>([]);
  const [questionCount, setQuestionCount] = useState(5);
  const [generatedQuiz, setGeneratedQuiz] = useState<ClassroomQuiz | null>(null);
  const [report, setReport] = useState<ClassroomReport | null>(null);
  const [lessonTopic, setLessonTopic] = useState("");
  const [lesson, setLesson] = useState<ClassroomLesson | null>(null);
  const [question, setQuestion] = useState("");
  const [questionAnswer, setQuestionAnswer] = useState<{
    answer: string;
    sources: ClassroomLesson["sources"];
  } | null>(null);
  const [quizzes, setQuizzes] = useState<ClassroomQuiz[]>([]);
  const [selectedQuizId, setSelectedQuizId] = useState("");
  const [quizAnswers, setQuizAnswers] = useState<Record<number, number>>({});
  const [quizAttempt, setQuizAttempt] = useState<ClassroomQuizAttempt | null>(null);

  const isStaff = user.role !== "student";
  const selectedSession = useMemo(
    () => sessions.find((session) => String(session.id) === selectedSessionId) ?? null,
    [sessions, selectedSessionId],
  );
  const selectedQuiz = useMemo(
    () => quizzes.find((quiz) => String(quiz.id) === selectedQuizId) ?? null,
    [quizzes, selectedQuizId],
  );

  async function loadSessions() {
    setLoading(true);
    try {
      const sessionResponse = await api.get<{ sessions: ClassroomSession[] }>("/classroom/sessions", token);
      setSessions(sessionResponse.sessions);
      setSelectedSessionId((current) => current || String(sessionResponse.sessions[0]?.id ?? ""));
      if (isStaff) {
        setMaterials(await api.get<StudyMaterial[]>("/academic/materials", token));
      }
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load classroom data.", "error");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadSessions();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, isStaff]);

  async function createSession(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (new Date(createEnd).getTime() <= new Date(createStart).getTime()) {
      notify("The scheduled end must be later than the start.", "error");
      return;
    }
    setBusy(true);
    try {
      const created = await api.post<ClassroomSession>("/classroom/sessions", {
        title: createTitle.trim(),
        subject: createSubject.trim(),
        class_name: createClass.trim(),
        scheduled_start: new Date(createStart).toISOString(),
        scheduled_end: new Date(createEnd).toISOString(),
      }, token);
      setSessions((current) => [created, ...current]);
      setSelectedSessionId(String(created.id));
      notify("Classroom session scheduled.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not create classroom session.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function assignMaterials(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSession || selectedMaterialIds.length === 0) return;
    setBusy(true);
    try {
      await api.post(`/classroom/sessions/${selectedSession.id}/materials`, {
        material_ids: selectedMaterialIds,
      }, token);
      setSelectedMaterialIds([]);
      notify("Study materials assigned to this session.", "success");
      await loadSessions();
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not assign materials.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function generateQuiz(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSession) return;
    setBusy(true);
    try {
      const created = await api.post<ClassroomQuiz>(
        `/classroom/sessions/${selectedSession.id}/quizzes`,
        { question_count: questionCount },
        token,
      );
      setGeneratedQuiz(created);
      notify("Classroom quiz generated from assigned materials.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not generate classroom quiz.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadReport() {
    if (!selectedSession) return;
    setBusy(true);
    try {
      setReport(await api.get<ClassroomReport>(`/classroom/sessions/${selectedSession.id}/report`, token));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load classroom report.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function requestLesson(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSession) return;
    setBusy(true);
    setLesson(null);
    try {
      const execution = await api.post<{ result: ClassroomLesson }>("/coordinator/execute", {
        task: "classroom_lesson",
        session_id: selectedSession.id,
        topic: lessonTopic.trim(),
      }, token);
      setLesson(execution.result);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not generate this lesson.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function askClassroomQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSession) return;
    setBusy(true);
    setQuestionAnswer(null);
    try {
      setQuestionAnswer(await api.post<{
        answer: string;
        sources: ClassroomLesson["sources"];
      }>(
        `/classroom/sessions/${selectedSession.id}/questions`,
        { question: question.trim() },
        token,
      ));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not submit classroom question.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function loadQuizzes() {
    if (!selectedSession) return;
    setBusy(true);
    setQuizAttempt(null);
    setQuizAnswers({});
    try {
      const response = await api.get<{ quizzes: ClassroomQuiz[] }>(
        `/classroom/sessions/${selectedSession.id}/quizzes`,
        token,
      );
      setQuizzes(response.quizzes);
      setSelectedQuizId(String(response.quizzes[0]?.id ?? ""));
      if (response.quizzes.length === 0) notify("No quizzes have been created for this session.", "info");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load session quizzes.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function submitClassroomQuiz(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedSession || !selectedQuiz) return;
    if (selectedQuiz.questions.some((item) => quizAnswers[item.id] === undefined)) {
      notify("Choose an answer for each question.", "error");
      return;
    }
    setBusy(true);
    try {
      const result = await api.post<ClassroomQuizAttempt>(
        `/classroom/sessions/${selectedSession.id}/quizzes/${selectedQuiz.id}/attempts`,
        {
          answers: selectedQuiz.questions.map((item) => ({
            question_id: item.id,
            selected_option: quizAnswers[item.id],
          })),
        },
        token,
      );
      setQuizAttempt(result);
      notify(`Quiz scored ${result.score} of ${result.total_questions}.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not submit quiz answers.", "error");
    } finally {
      setBusy(false);
    }
  }

  function toggleMaterial(materialId: string) {
    setSelectedMaterialIds((current) =>
      current.includes(materialId)
        ? current.filter((value) => value !== materialId)
        : [...current, materialId],
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="AUTONOMOUS CLASSROOM"
        title={isStaff ? "Classroom management" : "Your classrooms"}
        description={isStaff
          ? "Schedule sessions, assign approved material, generate quizzes and review reports."
          : "Join an enrolled session for material-grounded lessons, questions and interactive quizzes."}
        action={<button className="button button-secondary" disabled={loading} onClick={() => void loadSessions()} type="button">Refresh sessions</button>}
      />

      {isStaff ? (
        <div className="content-grid">
          <Panel title="Schedule a classroom session" description="Times are entered in your local timezone and sent as UTC timestamps.">
            <form className="form-grid" onSubmit={createSession}>
              <label className="field"><span>Session title</span><input maxLength={160} onChange={(event) => setCreateTitle(event.target.value)} required value={createTitle} /></label>
              <label className="field"><span>Subject</span><input maxLength={120} onChange={(event) => setCreateSubject(event.target.value)} required value={createSubject} /></label>
              <label className="field"><span>Class</span><input maxLength={120} onChange={(event) => setCreateClass(event.target.value)} required value={createClass} /></label>
              <label className="field"><span>Starts</span><input onChange={(event) => setCreateStart(event.target.value)} required type="datetime-local" value={createStart} /></label>
              <label className="field"><span>Ends</span><input onChange={(event) => setCreateEnd(event.target.value)} required type="datetime-local" value={createEnd} /></label>
              <div className="field-submit"><button className="button button-primary" disabled={busy} type="submit">{busy ? "Scheduling…" : "Schedule session"}</button></div>
            </form>
          </Panel>
          <Panel title="Select a session" description="Choose a session to assign materials, create quizzes or view its report.">
            <SessionSelector sessions={sessions} selectedId={selectedSessionId} onChange={setSelectedSessionId} />
            {selectedSession ? (
              <div className="selected-session-summary">
                <StatusPill status={selectedSession.status} />
                <strong>{selectedSession.title}</strong>
                <span>{selectedSession.subject} · {selectedSession.class_name}</span>
                <small>{formatDate(selectedSession.scheduled_start)} – {formatDate(selectedSession.scheduled_end)}</small>
              </div>
            ) : null}
          </Panel>
        </div>
      ) : (
        <Panel title="Enrolled sessions" description="The backend only lists sessions matching your subject/class enrollment.">
          <SessionSelector sessions={sessions} selectedId={selectedSessionId} onChange={setSelectedSessionId} />
          {loading ? <div className="skeleton-line" /> : null}
          {!loading && sessions.length === 0 ? (
            <EmptyState title="No enrolled classroom sessions" description="Ask Faculty to enroll you in a subject/class and schedule a session." />
          ) : null}
          {selectedSession ? (
            <div className="selected-session-summary">
              <StatusPill status={selectedSession.status} />
              <strong>{selectedSession.title}</strong>
              <span>{selectedSession.subject} · {selectedSession.class_name}</span>
              <small>{formatDate(selectedSession.scheduled_start)} – {formatDate(selectedSession.scheduled_end)}</small>
            </div>
          ) : null}
        </Panel>
      )}

      {isStaff && selectedSession ? (
        <>
          <div className="content-grid spaced-panel">
            <Panel title="Assign study materials" description="Only existing staff-uploaded indexed materials can be assigned.">
              {materials.length === 0 ? (
                <EmptyState title="No indexed materials" description="Upload a PDF in Study materials before assigning it here." />
              ) : (
                <form className="form-stack" onSubmit={assignMaterials}>
                  <div className="material-check-list">
                    {materials.map((material) => (
                      <label className="check-row" key={material.id}>
                        <input
                          checked={selectedMaterialIds.includes(material.id) || selectedSession.assigned_material_ids.includes(material.id)}
                          disabled={selectedSession.assigned_material_ids.includes(material.id)}
                          onChange={() => toggleMaterial(material.id)}
                          type="checkbox"
                        />
                        <span><strong>{material.filename}</strong><small>{material.page_count} pages · {selectedSession.assigned_material_ids.includes(material.id) ? "Already assigned" : "Available to assign"}</small></span>
                      </label>
                    ))}
                  </div>
                  <button className="button button-secondary" disabled={busy || selectedMaterialIds.length === 0 || selectedSession.status !== "scheduled"} type="submit">
                    Assign selected materials
                  </button>
                  {selectedSession.status !== "scheduled" ? <p className="field-help">Material assignments are locked once the session starts.</p> : null}
                </form>
              )}
            </Panel>
            <Panel title="Generate classroom quiz" description="Question content is generated from this session's assigned material.">
              <form className="form-stack" onSubmit={generateQuiz}>
                <label className="field"><span>Number of questions</span><input max={10} min={1} onChange={(event) => setQuestionCount(Number(event.target.value))} type="number" value={questionCount} /></label>
                <button className="button button-primary" disabled={busy || selectedSession.assigned_material_ids.length === 0 || selectedSession.status === "completed"} type="submit">{busy ? "Generating…" : "Generate quiz"}</button>
                {selectedSession.assigned_material_ids.length === 0 ? <p className="field-help">Assign material before generating a quiz.</p> : null}
              </form>
            </Panel>
            <Panel title="Session report" description="Roster activity and quiz performance from the classroom agent.">
              <button className="button button-secondary" disabled={busy} onClick={() => void loadReport()} type="button">Load session report</button>
            </Panel>
          </div>
          <Panel title="Faculty lesson access" className="spaced-panel">
            <p className="muted">
              Lesson generation is available only to enrolled Students through the existing backend role guard.
              Faculty lesson preview is not exposed by the current API.
            </p>
          </Panel>
        </>
      ) : null}

      {!isStaff && selectedSession ? (
        <Panel title="Participate in this session" description="Lessons, questions and quiz attempts require an active session and your roster enrollment.">
          <div className="classroom-tools-grid">
            <form className="form-stack classroom-tool" onSubmit={requestLesson}>
              <h3>Structured lesson</h3>
              <label className="field"><span>Topic</span><input maxLength={200} minLength={2} onChange={(event) => setLessonTopic(event.target.value)} required value={lessonTopic} /></label>
              <button className="button button-primary" disabled={busy || selectedSession.status !== "active"} type="submit">Generate grounded lesson</button>
            </form>
            <form className="form-stack classroom-tool" onSubmit={askClassroomQuestion}>
              <h3>Ask a classroom question</h3>
              <label className="field"><span>Question</span><textarea maxLength={2000} minLength={3} onChange={(event) => setQuestion(event.target.value)} required rows={3} value={question} /></label>
              <button className="button button-secondary" disabled={busy || selectedSession.status !== "active"} type="submit">Ask the class agent</button>
            </form>
            <div className="form-stack classroom-tool">
              <h3>Practice quiz</h3>
              <p className="muted">Load quizzes created by Faculty for this session.</p>
              <button className="button button-secondary" disabled={busy} onClick={() => void loadQuizzes()} type="button">Load available quizzes</button>
              {quizzes.length > 0 ? (
                <label className="field"><span>Quiz</span><select onChange={(event) => { setSelectedQuizId(event.target.value); setQuizAnswers({}); setQuizAttempt(null); }} value={selectedQuizId}>{quizzes.map((quiz) => <option key={quiz.id} value={quiz.id}>{quiz.title}</option>)}</select></label>
              ) : null}
            </div>
          </div>
          {selectedSession.status !== "active" ? <ErrorCallout>Session participation is currently unavailable. The scheduled window is {formatDate(selectedSession.scheduled_start)} to {formatDate(selectedSession.scheduled_end)}.</ErrorCallout> : null}
          {lesson ? <LessonDisplay lesson={lesson} /> : null}
          {questionAnswer ? <AnswerDisplay answer={questionAnswer.answer} sources={questionAnswer.sources} title="Classroom answer" /> : null}
          {selectedQuiz ? (
            <form className="practice-quiz" onSubmit={submitClassroomQuiz}>
              {selectedQuiz.questions.map((item) => (
                <fieldset className="quiz-question" key={item.id}>
                  <legend>{item.position}. {item.question}</legend>
                  {item.options.map((option, index) => (
                    <label className="option-row" key={`${item.id}-${index}`}>
                      <input
                        checked={quizAnswers[item.id] === index}
                        disabled={quizAttempt !== null}
                        name={`classroom-${item.id}`}
                        onChange={() => setQuizAnswers((current) => ({ ...current, [item.id]: index }))}
                        type="radio"
                      />
                      <span>{option}</span>
                    </label>
                  ))}
                  {quizAttempt ? <p className={quizAttempt.answers.find((value) => value.question_id === item.id)?.is_correct ? "result-correct" : "result-incorrect"}>
                    {quizAttempt.answers.find((value) => value.question_id === item.id)?.is_correct ? "Correct" : "Review explanation"}: {quizAttempt.answers.find((value) => value.question_id === item.id)?.explanation}
                  </p> : null}
                </fieldset>
              ))}
              {!quizAttempt ? <button className="button button-primary" disabled={busy || selectedSession.status !== "active"} type="submit">Submit classroom quiz</button> : null}
              {quizAttempt ? <div className="score-banner"><span className="score-number">{quizAttempt.percentage.toFixed(0)}%</span><span><strong>{quizAttempt.score} / {quizAttempt.total_questions}</strong><small>Result returned by the classroom agent</small></span></div> : null}
            </form>
          ) : null}
          <p className="field-help spaced-note">The backend returns your quiz score when submitted but has no endpoint for historical personal classroom participation reports.</p>
        </Panel>
      ) : null}

      {generatedQuiz ? (
        <Panel title={generatedQuiz.title} description={`${generatedQuiz.questions.length} questions · answer keys remain hidden`} className="spaced-panel">
          {generatedQuiz.questions.map((item) => <div className="generated-question" key={item.id}><strong>{item.position}. {item.question}</strong><span>{item.options.join(" · ")}</span></div>)}
        </Panel>
      ) : null}

      {report ? <ClassroomReportPanel report={report} /> : null}
    </>
  );
}

function SessionSelector({
  sessions,
  selectedId,
  onChange,
}: {
  sessions: ClassroomSession[];
  selectedId: string;
  onChange: (value: string) => void;
}) {
  if (sessions.length === 0) {
    return <EmptyState title="No sessions available" description="Sessions matching your role and enrollment will appear here." />;
  }
  return (
    <label className="field">
      <span>Classroom session</span>
      <select onChange={(event) => onChange(event.target.value)} value={selectedId}>
        {sessions.map((session) => (
          <option key={session.id} value={session.id}>
            {session.title} · {session.subject}/{session.class_name} · {session.status}
          </option>
        ))}
      </select>
    </label>
  );
}

function LessonDisplay({ lesson }: { lesson: ClassroomLesson }) {
  return (
    <div className="lesson-display">
      <h3>{lesson.topic}</h3>
      <p className="field-help">Response language: {lesson.response_language}</p>
      <h4>Learning objectives</h4>
      <ul>{lesson.learning_objectives.map((objective) => <li key={objective}>{objective}</li>)}</ul>
      {lesson.sections.map((section) => (
        <section className="lesson-section" key={section.title}>
          <h4>{section.title}</h4>
          <p>{section.explanation}</p>
          <ul>{section.key_points.map((point) => <li key={point}>{point}</li>)}</ul>
        </section>
      ))}
      <p className="lesson-recap"><strong>Recap</strong><br />{lesson.recap}</p>
      <Sources sources={lesson.sources} />
    </div>
  );
}

function AnswerDisplay({
  answer,
  sources,
  title,
}: {
  answer: string;
  sources: ClassroomLesson["sources"];
  title: string;
}) {
  return (
    <div className="lesson-display">
      <h3>{title}</h3>
      <p>{answer}</p>
      <Sources sources={sources} />
    </div>
  );
}

function Sources({ sources }: { sources: ClassroomLesson["sources"] }) {
  return (
    <div className="source-list">
      <h4>Sources</h4>
      {sources.length === 0 ? <p className="muted">No source references returned.</p> : null}
      {sources.map((source) => <div className="source-item" key={`${source.material_id}-${source.page_number}-${source.chunk_index}`}><span className="source-page">p. {source.page_number}</span><span><strong>{source.filename}</strong><small>{source.material_id}</small></span></div>)}
    </div>
  );
}

function ClassroomReportPanel({ report }: { report: ClassroomReport }) {
  return (
    <Panel title={`Session report · ${report.session.title}`} description={`${report.participants} participants of ${report.enrolled_students} enrolled · ${report.total_activities} activities`} className="spaced-panel">
      <div className="report-stat-row">
        <span><strong>{report.questions_asked}</strong><small>Questions</small></span>
        <span><strong>{report.lessons_requested}</strong><small>Lessons</small></span>
        <span><strong>{report.quiz_attempts}</strong><small>Quiz attempts</small></span>
        <span><strong>{formatPercent(report.average_quiz_percentage)}</strong><small>Average score</small></span>
      </div>
      {report.students.length === 0 ? <EmptyState title="No enrolled students" description="No roster entries were returned for this session." /> : (
        <div className="table-scroll"><table><thead><tr><th>Student</th><th>Activities</th><th>Questions</th><th>Lessons</th><th>Quiz attempts</th><th>Average quiz</th></tr></thead>
          <tbody>{report.students.map((student) => <tr key={student.student_id}><td><strong>{student.student_name}</strong></td><td>{student.activity_count}</td><td>{student.questions_asked}</td><td>{student.lessons_requested}</td><td>{student.quiz_attempts}</td><td>{formatPercent(student.average_quiz_percentage)}</td></tr>)}</tbody>
        </table></div>
      )}
    </Panel>
  );
}
