import { useEffect, useState, type FormEvent } from "react";

import { api } from "../api/client";
import { EmptyState, ErrorCallout, formatDate, PageHeader, Panel } from "../components/ui";
import type {
  AcademicAnswer,
  LanguageCode,
  PracticeQuiz,
  QuizAttempt,
  StudyMaterial,
} from "../types/api";

const languageNames: Record<LanguageCode, string> = {
  en: "English",
  kn: "Kannada",
  hi: "Hindi",
};

export function AcademicPage({
  token,
  notify,
}: {
  token: string;
  notify: (message: string, kind?: "success" | "error" | "info") => void;
}) {
  const [materials, setMaterials] = useState<StudyMaterial[]>([]);
  const [preferredLanguage, setPreferredLanguage] = useState<LanguageCode>("en");
  const [loading, setLoading] = useState(true);
  const [question, setQuestion] = useState("");
  const [selectedMaterialIds, setSelectedMaterialIds] = useState<string[]>([]);
  const [simpleEnglish, setSimpleEnglish] = useState(false);
  const [answer, setAnswer] = useState<AcademicAnswer | null>(null);
  const [questionBusy, setQuestionBusy] = useState(false);
  const [quizMaterial, setQuizMaterial] = useState("");
  const [questionCount, setQuestionCount] = useState(5);
  const [quiz, setQuiz] = useState<PracticeQuiz | null>(null);
  const [quizAnswers, setQuizAnswers] = useState<Record<number, number>>({});
  const [attempt, setAttempt] = useState<QuizAttempt | null>(null);
  const [quizBusy, setQuizBusy] = useState(false);

  async function loadData() {
    setLoading(true);
    const [materialsResult, preferenceResult] = await Promise.allSettled([
      api.get<StudyMaterial[]>("/academic/materials", token),
      api.get<{ preferred_language: LanguageCode }>("/multilingual/preference", token),
    ]);
    if (materialsResult.status === "fulfilled") {
      setMaterials(materialsResult.value);
      setQuizMaterial((current) => current || materialsResult.value[0]?.id || "");
    } else {
      notify(materialsResult.reason instanceof Error ? materialsResult.reason.message : "Could not load materials.", "error");
    }
    if (preferenceResult.status === "fulfilled") {
      setPreferredLanguage(preferenceResult.value.preferred_language);
    } else {
      notify(preferenceResult.reason instanceof Error ? preferenceResult.reason.message : "Could not load language preference.", "error");
    }
    setLoading(false);
  }

  useEffect(() => {
    void loadData();
    // Load once per authenticated session.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token]);

  async function saveLanguage(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    try {
      const saved = await api.put<{ preferred_language: LanguageCode }>(
        "/multilingual/preference",
        { preferred_language: preferredLanguage },
        token,
      );
      setPreferredLanguage(saved.preferred_language);
      notify(`Response language set to ${languageNames[saved.preferred_language]}.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not save your language preference.", "error");
    }
  }

  async function askQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuestionBusy(true);
    setAnswer(null);
    try {
      const payload: {
        question: string;
        simple_english: boolean;
        material_ids?: string[];
      } = {
        question: question.trim(),
        simple_english: simpleEnglish,
      };
      if (selectedMaterialIds.length > 0) payload.material_ids = selectedMaterialIds;
      const result = await api.post<AcademicAnswer>("/academic/questions", payload, token);
      setAnswer(result);
    } catch (error) {
      notify(error instanceof Error ? error.message : "The assistant could not answer this question.", "error");
    } finally {
      setQuestionBusy(false);
    }
  }

  async function generateQuiz(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setQuizBusy(true);
    setQuiz(null);
    setAttempt(null);
    try {
      const generated = await api.post<PracticeQuiz>(
        "/academic/quizzes",
        { material_id: quizMaterial, question_count: questionCount, simple_english: simpleEnglish },
        token,
      );
      setQuiz(generated);
      setQuizAnswers({});
      notify("Practice quiz generated from the selected study material.", "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Quiz generation failed.", "error");
    } finally {
      setQuizBusy(false);
    }
  }

  async function submitQuiz(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!quiz) return;
    if (quiz.questions.some((item) => quizAnswers[item.id] === undefined)) {
      notify("Choose an answer for each question before submitting.", "error");
      return;
    }
    setQuizBusy(true);
    try {
      const result = await api.post<QuizAttempt>(
        `/academic/quizzes/${quiz.id}/submit`,
        {
          answers: quiz.questions.map((item) => ({
            question_id: item.id,
            selected_option: quizAnswers[item.id],
          })),
        },
        token,
      );
      setAttempt(result);
      notify(`Quiz scored ${result.score} of ${result.total_questions}.`, "success");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Quiz submission failed.", "error");
    } finally {
      setQuizBusy(false);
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
        eyebrow="ACADEMIC ASSISTANCE"
        title="Study with context"
        description="Ask questions grounded in indexed course materials, then practice with a scored quiz."
        action={<button className="button button-secondary" disabled={loading} onClick={() => void loadData()} type="button">Refresh materials</button>}
      />
      <div className="content-grid">
        <Panel title="Response language" description="Your preference is used by multilingual academic and classroom workflows.">
          <form className="inline-form" onSubmit={saveLanguage}>
            <label className="field">
              <span>Preferred language</span>
              <select onChange={(event) => setPreferredLanguage(event.target.value as LanguageCode)} value={preferredLanguage}>
                {Object.entries(languageNames).map(([code, label]) => <option key={code} value={code}>{label}</option>)}
              </select>
            </label>
            <button className="button button-secondary" type="submit">Save preference</button>
          </form>
        </Panel>

        <Panel title="Available study material" description="Select one or more files to narrow question retrieval.">
          {loading ? <div className="skeleton-line" /> : null}
          {!loading && materials.length === 0 ? (
            <EmptyState title="No indexed material available" description="Ask Faculty to upload a text-based PDF before using grounded assistance." />
          ) : null}
          {materials.length > 0 ? (
            <div className="material-check-list">
              {materials.map((material) => (
                <label className="check-row" key={material.id}>
                  <input
                    checked={selectedMaterialIds.includes(material.id)}
                    onChange={() => toggleMaterial(material.id)}
                    type="checkbox"
                  />
                  <span><strong>{material.filename}</strong><small>{material.page_count} pages · {material.chunk_count} indexed chunks</small></span>
                </label>
              ))}
            </div>
          ) : null}
        </Panel>
      </div>

      <Panel title="Ask the Academic Assistance Agent" description="Answers require relevant indexed material and include source references.">
        {materials.length === 0 && !loading ? (
          <ErrorCallout>There are no materials to ground answers in. Upload a PDF as Faculty/Admin first.</ErrorCallout>
        ) : null}
        <form className="form-stack" onSubmit={askQuestion}>
          <label className="field">
            <span>Your question</span>
            <textarea maxLength={2000} minLength={3} onChange={(event) => setQuestion(event.target.value)} placeholder="Ask a question about your course material…" required rows={4} value={question} />
          </label>
          <label className="check-row check-simple">
            <input checked={simpleEnglish} onChange={(event) => setSimpleEnglish(event.target.checked)} type="checkbox" />
            <span><strong>Use simple English</strong><small>Request a simpler explanation where supported.</small></span>
          </label>
          <div>
            <button className="button button-primary" disabled={questionBusy || loading || materials.length === 0} type="submit">
              {questionBusy ? "Searching materials…" : "Ask question"}
            </button>
          </div>
        </form>
      </Panel>

      {answer ? (
        <Panel title="Grounded answer" description={`${languageNames[answer.detected_language]} question · response in ${languageNames[answer.response_language]}`} className="spaced-panel">
          <div className="answer-text">{answer.answer}</div>
          <div className="source-list">
            <h3>Sources returned by retrieval</h3>
            {answer.sources.length === 0 ? <p className="muted">No source references were returned.</p> : null}
            {answer.sources.map((source) => (
              <div className="source-item" key={`${source.material_id}-${source.page_number}-${source.chunk_index}`}>
                <span className="source-page">p. {source.page_number}</span>
                <span><strong>{source.filename}</strong><small>Chunk {source.chunk_index + 1} · {source.material_id}</small></span>
              </div>
            ))}
          </div>
        </Panel>
      ) : null}

      <Panel title="Practice quiz" description="Quiz questions come from an indexed study material; answer keys are hidden until scoring.">
        <form className="inline-form quiz-config" onSubmit={generateQuiz}>
          <label className="field">
            <span>Study material</span>
            <select onChange={(event) => setQuizMaterial(event.target.value)} required value={quizMaterial}>
              <option value="">Select a material</option>
              {materials.map((material) => <option key={material.id} value={material.id}>{material.filename}</option>)}
            </select>
          </label>
          <label className="field field-count">
            <span>Questions</span>
            <input max={10} min={1} onChange={(event) => setQuestionCount(Number(event.target.value))} type="number" value={questionCount} />
          </label>
          <button className="button button-secondary" disabled={quizBusy || !quizMaterial} type="submit">
            {quizBusy ? "Generating…" : "Generate quiz"}
          </button>
        </form>
        {quiz ? (
          <form className="practice-quiz" onSubmit={submitQuiz}>
            <div className="quiz-meta"><strong>{quiz.material_filename}</strong><span>{quiz.questions.length} questions</span></div>
            {quiz.questions.map((item) => (
              <fieldset className="quiz-question" key={item.id}>
                <legend>{item.position}. {item.question}</legend>
                {item.options.map((option, index) => (
                  <label className="option-row" key={`${item.id}-${index}`}>
                    <input
                      checked={quizAnswers[item.id] === index}
                      disabled={attempt !== null}
                      name={`practice-${item.id}`}
                      onChange={() => setQuizAnswers((current) => ({ ...current, [item.id]: index }))}
                      type="radio"
                    />
                    <span>{option}</span>
                  </label>
                ))}
                {attempt ? <AnswerFeedback answer={attempt.answers.find((result) => result.question_id === item.id)} options={item.options} /> : null}
              </fieldset>
            ))}
            {!attempt ? <button className="button button-primary" disabled={quizBusy} type="submit">Submit answers</button> : null}
            {attempt ? (
              <div className="score-banner">
                <span className="score-number">{attempt.percentage.toFixed(0)}%</span>
                <span><strong>Score: {attempt.score} / {attempt.total_questions}</strong><small>Submitted {formatDate(attempt.submitted_at)}</small></span>
              </div>
            ) : null}
          </form>
        ) : null}
      </Panel>
    </>
  );
}

function AnswerFeedback({
  answer,
  options,
}: {
  answer: QuizAttempt["answers"][number] | undefined;
  options: string[];
}) {
  if (!answer) return null;
  return (
    <div className={answer.is_correct ? "answer-feedback correct" : "answer-feedback incorrect"}>
      <strong>{answer.is_correct ? "Correct" : `Correct answer: ${options[answer.correct_option]}`}</strong>
      <span>{answer.explanation}</span>
    </div>
  );
}
