// 与后端约定的数据契约。后端字段调整时只需要改这里。
export type Role = 'student' | 'teacher' | 'admin'

export interface User {
  platformAdmin: boolean
  teacherApproved: boolean
  classId: string | null
  id: string
  name: string
  role: Role
  studentNo?: string
  className?: string
  avatar?: string
}

export interface ManagedUser {
  id: string
  account: string
  name: string
  role: Role
  teacherApproved: boolean
  studentNo: string | null
  classId: string | null
  className: string
  createdAt: string
}

export interface ManagedUserInput {
  account: string
  name: string
  role: Role
  studentNo: string | null
  classId: string | null
  password: string
}

export interface LoginPayload {
  account: string
  password: string
}

export interface RegisterPayload {
  account: string
  name: string
  studentNo: string
  inviteCode: string
  password: string
}

export interface TeacherRegisterPayload {
  account: string
  name: string
  password: string
}

export interface TeacherRegisterResult {
  message: string
  pendingApproval: boolean
}

export interface LoginResult {
  token: string
  user: User
}

export type AssignmentStatus = 'open' | 'closed'

export interface Rubric {
  weights: Record<GradingStage['stage'], number>
  fixtures: string[]
  topic: string
}

export interface Assignment {
  gradingConfig?: Rubric | null
  id: string
  title: string
  requirement: string
  referenceImage?: string
  expectedResult?: QueryResult | null
  referenceSql?: string | null
  hasReferenceSql?: boolean
  hasExpectedResult?: boolean
  ignoreRowOrder?: boolean
  initSql?: string
  classId: string
  className: string
  deadline: string
  status: AssignmentStatus
  submitted?: boolean
  myStatus?: SubmissionStatus
  submissionCount?: number
  passRate?: number
  createdAt: string
}

export type SubmissionStatus =
  | 'draft'
  | 'queued'
  | 'grading'
  | 'passed'
  | 'failed_review'
  | 'failed_sql'
  | 'failed_requirement'
  | 'failed_execution'
  | 'failed_image'
  | 'error'
  | 'needs_review'

export interface Attendance {
  code?: string
  id: string
  title: string
  classId: string
  className: string
  startedAt: string
  endsAt: string
  active: boolean
  signedAt?: string | null
  total?: number
  signed?: number
}

export interface AttendanceEntry {
  id: string
  name: string
  studentNo: string | null
  signedAt: string | null
}

export interface TeachingResource {
  id: string
  classId: string
  className: string
  filename: string
  description: string
  size: number
  createdAt: string
}

export interface ProjectPreview {
  maxScore: number
  format: 'practice'
  chapters: { title: string; lines: number; images: number }[]
  title: string
  setupSql: string
  warnings: string[]
  questions: { title: string; requirement: string; sql: string; images: string[]; documentOnly: boolean }[]
}

export interface RubricItem {
  name: string
  maximum: number
  description: string
}

export interface ProjectRubricConfig {
  items: RubricItem[]
}

export interface Period {
  rubric: ProjectRubricConfig | null
  maxScore: number
  id: string
  name: string
  classId: string
  className: string
  format: 'practice'
  attempts: number
  start: string
  deadline: string
  hasTemplate: boolean
  studentCount?: number
  submittedCount?: number
  phase: 'upcoming' | 'closed' | 'open'
}
export interface PeriodStudent {
  id: string
  name: string
  studentNo: string | null
  count: number
  deadline: string
}
export interface ProjectRow {
  published: boolean
  periodId: string | null
  periodName: string | null
  classId: string | null
  maxScore: number
  submissionLimit: number
  id: string
  title: string
  studentName: string
  studentNo: string | null
  className: string | null
  questionCount: number
  submissionCount: number
  submittedAt: string
  score: number | null
  status: 'queued' | 'running' | 'passed' | 'needs_review' | 'error'
  progress: string
}

export interface ProjectReport {
  diagnosticVersion: number
  review: { revision: number; reviewer: string; time: string; comment: string; aiScore: number } | null
  maxScore: number
  rubricVersion: string | null
  rubric: ProjectRubricConfig | null
  chapters?: {
    title: string; weight: number; score: number; review: boolean
    items: { name: string; maximum: number; description?: string; score: number; aiScore?: number; comment: string }[]
  }[]
  baseScore: number
  difficultyBonus: number | null
  score: number
  pending: number
  prefix: string | null
  questions: {
    difficulty: { level: string; points: number; reason: string } | null
    title: string; status: string; weight: number; score: number; verification?: string; notes: string[]; stages: GradingStage[]
  }[]
}

export interface GradingStage {
  stage: 'sql_audit' | 'requirement' | 'execution' | 'image_match' | 'quality'
  deducted: number
  archivedFeedback: boolean
  ok: boolean
  report: string
}

export interface GradingScoreBreakdown {
  sql_audit: number
  requirement: number
  execution: number
  image_match: number
  quality?: number
}

export interface GradingRaw {
  missing_deduction_reason?: boolean
  tests_passed?: number
  tests_total?: number
  model?: string
  version?: string
  cases?: { ok: boolean | null; report: string }[]
  result_preview?: QueryResult
  score_breakdown?: GradingScoreBreakdown
  score_total?: number
  score_weights?: GradingScoreBreakdown
  score_before_cap?: number
  review_score_cap?: number | null
  [key: string]: unknown
}

export interface QueryResult {
  columns: string[]
  rows: (string | number | boolean | null)[][]
  truncated?: boolean
  costMs?: number
}

export interface Submission {
  published: boolean
  submissionCount?: number | null
  taskId?: string | null
  id: string
  assignmentId: string
  assignmentTitle: string
  studentId: string
  studentName: string
  studentNo: string
  className: string
  sqlText: string
  submittedAt: string
  status: SubmissionStatus
  score?: number | null
  stages: GradingStage[]
  teacherComment?: string
  aiRaw?: GradingRaw | null
  fileName?: string
}

export interface SandboxSession {
  sessionId: string
  database: string
  schema: SchemaTable[]
}

export interface SchemaTable {
  name: string
  columns: { name: string; type: string; key?: 'PK' | 'FK' }[]
}

export interface ExecuteResult {
  schema?: SchemaTable[] | null
  ok: boolean
  message?: string
  errorLine?: number
  result?: QueryResult
  explain?: string
}

export interface GradingTask {
  progress?: string
  ahead?: number
  submissionStatus?: SubmissionStatus | null
  taskId: string
  submissionId: string
  status: 'queued' | 'running' | 'done' | 'error'
  stages: GradingStage[]
  score?: number
  error?: string
  outputs?: GradingRaw
}

export interface ExportJob {
  jobId: string
  scope: 'assignment' | 'class' | 'term' | 'period' | 'project'
  content: 'grades' | 'originals' | 'reports' | 'both'
  format: 'xlsx' | 'csv' | 'zip'
  status: 'queued' | 'running' | 'done' | 'error'
  progress: number
  fileUrl?: string
  createdAt: string
}

export interface DashboardStats {
  pendingReviews: number
  gradingErrors: number
  passRate: number
  totalSubmissions: number
  todaySubmissions: number
  trend: { date: string; submitted: number; passed: number }[]
  scoreDistribution: { range: string; count: number }[]
  topErrors: { type: string; count: number }[]
  assignmentPassRate: { title: string; passRate: number }[]
}

export type ManagedClass = Pick<ClassInfo, 'id' | 'name' | 'teacherId' | 'studentCount'>
export type ClassOption = Pick<ClassInfo, 'id' | 'name'>

export interface ClassInfo {
  teacherId: string | null
  expiresAt: string | null
  id: string
  name: string
  inviteCode: string | null
  studentCount: number
  assignmentCount: number
  passRate: number
}

export interface StudentRow {
  submissionCount: number
  id: string
  name: string
  studentNo: string
  totalScore: number
}

export interface Paged<T> {
  list: T[]
  total: number
  page: number
  pageSize: number
}

export interface SystemSettings {
  passScore: number
  maxSubmissionsPerDay: number
  sandboxTimeoutMs: number
  sandboxRowLimit: number
  modelName: string
}
