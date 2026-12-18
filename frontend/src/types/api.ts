export type UserRole = "student" | "faculty" | "admin";
export type LanguageCode = "en" | "kn" | "hi";

export interface User {
  id: number;
  name: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface AttendanceSummary {
  student_id: number;
  student_name: string;
  subject: string;
  class_name: string;
  sessions_held: number;
  sessions_attended: number;
  attendance_percentage: number;
}

export interface AttendanceHistoryEntry {
  session_id: number;
  subject: string;
  class_name: string;
  marked_at: string;
}

export interface StudentAttendance {
  history: AttendanceHistoryEntry[];
  summaries: AttendanceSummary[];
}

export interface AttendanceReport {
  subject: string;
  class_name: string;
  sessions_held: number;
  students: AttendanceSummary[];
}

export interface AttendanceSession {
  id: number;
  subject: string;
  class_name: string;
  created_at: string;
  expires_at: string;
  qr_code_data_uri?: string;
}

export interface AttendanceRecord {
  id: number;
  session_id: number;
  student_id: number;
  student_name: string;
  marked_at: string;
}

export interface SessionRecords {
  session: AttendanceSession;
  records: AttendanceRecord[];
}

export interface StudyMaterial {
  id: string;
  filename: string;
  uploader_id: number;
  page_count: number;
  chunk_count: number;
  created_at: string;
}

export interface SourceReference {
  material_id: string;
  filename: string;
  page_number: number;
  chunk_index: number;
}

export interface AcademicAnswer {
  answer: string;
  sources: SourceReference[];
  detected_language: LanguageCode;
  response_language: LanguageCode;
}

export interface QuizQuestion {
  id: number;
  position: number;
  question: string;
  options: string[];
}

export interface PracticeQuiz {
  id: number;
  material_id: string;
  material_filename: string;
  created_at: string;
  questions: QuizQuestion[];
}

export interface QuizAnswerResult {
  question_id: number;
  selected_option: number | null;
  correct_option: number;
  is_correct: boolean;
  explanation: string;
}

export interface QuizAttempt {
  attempt_id: number;
  score: number;
  total_questions: number;
  percentage: number;
  submitted_at: string;
  answers: QuizAnswerResult[];
}

export type ClassroomSessionStatus =
  | "scheduled"
  | "active"
  | "awaiting_completion"
  | "completed";

export interface ClassroomSession {
  id: number;
  title: string;
  subject: string;
  class_name: string;
  scheduled_start: string;
  scheduled_end: string;
  status: ClassroomSessionStatus;
  created_by_id: number;
  created_at: string;
  completed_at: string | null;
  assigned_material_ids: string[];
}

export interface ClassroomLesson {
  session_id: number;
  topic: string;
  learning_objectives: string[];
  sections: {
    title: string;
    explanation: string;
    key_points: string[];
  }[];
  recap: string;
  response_language: string;
  sources: SourceReference[];
}

export interface ClassroomQuiz {
  id: number;
  session_id: number;
  title: string;
  created_at: string;
  questions: QuizQuestion[];
}

export interface ClassroomQuizAttempt extends QuizAttempt {
  quiz_id: number;
}

export interface ClassroomParticipant {
  student_id: number;
  student_name: string;
  activity_count: number;
  questions_asked: number;
  lessons_requested: number;
  quiz_attempts: number;
  average_quiz_percentage: number | null;
}

export interface ClassroomReport {
  session: ClassroomSession;
  enrolled_students: number;
  participants: number;
  total_activities: number;
  questions_asked: number;
  lessons_requested: number;
  quiz_attempts: number;
  average_quiz_percentage: number | null;
  students: ClassroomParticipant[];
}

export interface DepartmentNotification {
  id: number;
  session_id: number;
  session_title: string;
  subject: string;
  class_name: string;
  completed_at: string;
  created_at: string;
  read_at: string | null;
}

export interface CoordinatorExecution {
  execution_id: string;
  task: string;
  status: "completed";
  selected_agents: string[];
  started_at: string;
  completed_at: string;
  result: Record<string, unknown>;
}

export interface CoordinatorExecutionLog {
  execution_id: string;
  task: string;
  status: "running" | "completed" | "failed";
  selected_agents: string[];
  started_at: string;
  completed_at: string | null;
  error_code: string | null;
}
