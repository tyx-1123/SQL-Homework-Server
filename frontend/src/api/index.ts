import { ENDPOINTS } from './endpoints'
import { download, request, upload } from './http'
import type {
  Attendance, AttendanceEntry, TeachingResource,
  Assignment, ClassInfo, ClassOption, ManagedClass, DashboardStats, ExecuteResult, ExportJob, GradingTask,
  LoginPayload, LoginResult, Paged, QueryResult, SandboxSession, StudentRow, Submission,
  SystemSettings, User, ManagedUser, ManagedUserInput, RegisterPayload, TeacherRegisterPayload,
  TeacherRegisterResult, ProjectPreview, ProjectRow, ProjectReport, Period, PeriodStudent, ProjectRubricConfig,
} from '../types'

/**
 * 与业务后端的唯一数据入口。
 * 模型服务、MySQL 执行器和密钥都只在后端，前端不直连内部服务。
 */
const projects = ENDPOINTS.projects
const periods = '/project-periods'
export const periodApi = {
  list: () => request<Period[]>(periods),
  defaultRubric: () => request<ProjectRubricConfig>(periods + '/rubric/default'),
  extractRubric: (file: File) => upload<ProjectRubricConfig & { warnings: string[] }>(periods + '/rubric/extract', file),
  updateRubric: (id: string, rubric: ProjectRubricConfig | null) =>
    request<Pick<Period, 'rubric' | 'maxScore'>>(periods + '/' + id + '/rubric', { method: 'PUT', body: { rubric } }),
  create: (fields: Record<string, string | string[]>, template?: File) =>
    upload<{ id: string }>(periods, template, fields, 'template'),
  template: (id: string) => download(periods + '/' + id + '/template', '大作业模板.docx'),
  roster: (id: string) => request<PeriodStudent[]>(periods + '/' + id + '/roster'),
  extend: (id: string, student: string, deadline: string) =>
    request(periods + '/' + id + '/extensions/' + student, { method: 'PUT', body: { deadline } }),
}
export const projectApi = {
  review: (id: string, revision: number, scores: number[], comment: string) =>
    request(projects + '/' + id + '/review', { method: 'POST', body: { revision, scores, comment } }),
  preview: (file: File, periodId: string) => upload<ProjectPreview>(projects + '/preview', file, { periodId }),
  submit: (file: File, title: string, setup: string, requestId: string, periodId: string) =>
    upload<{ id: string }>(projects, file, { title, setup, requestId, periodId }),
  list: () => request<ProjectRow[]>(projects),
  report: (id: string) => request<ProjectReport>(projects + '/' + id),
  downloadWord: (row: ProjectRow, grading: boolean) => {
    const name = [row.studentNo, row.studentName, row.title].filter(Boolean).join('_')
      .replace(/[^\p{L}\p{N}_-]+/gu, '_').slice(0, 70)
    return download(projects + '/' + row.id + (grading ? '/report.docx' : '/download'),
      name + '_第' + row.submissionCount + '次' + (grading ? '_评分报告' : '_原件') + '.docx')
  },
  retry: (id: string) => request(projects + '/' + id + '/retry', { method: 'POST' }),
}

export const attendanceApi = {
  list: () => request<Attendance[]>('/attendance'),
  start: (body: { classId: string; title: string; minutes: number; code: string }) =>
    request<{ id: string }>('/attendance', { method: 'POST', body }),
  sign: (id: string, code: string) =>
    request<{ signedAt: string }>(`/attendance/${id}/sign`, { method: 'POST', body: { code } }),
  close: (id: string) => request<void>(`/attendance/${id}/close`, { method: 'POST' }),
  roster: (id: string) => request<AttendanceEntry[]>(`/attendance/${id}/roster`),
  exportRoster: (item: Attendance) => download(`/attendance/${item.id}/roster.csv`,
    [item.className, item.title, item.startedAt.slice(0, 10), '签到表.csv'].join('-').replace(/[<>:"/\\|?*]/g, '_')),
}

export const resourceApi = {
  list: () => request<TeachingResource[]>('/resources'),
  upload: (file: File, classId: string, description: string) =>
    upload<TeachingResource>('/resources', file, { classId, description }),
  download: (item: TeachingResource) => download(`/resources/${item.id}/download`, item.filename),
  remove: (id: string) => request<void>(`/resources/${id}`, { method: 'DELETE' }),
}

export const authApi = {
  login: (payload: LoginPayload) =>
    request<LoginResult>(ENDPOINTS.auth.login, { method: 'POST', body: payload }),
  me: () => request<User>(ENDPOINTS.auth.me),
  register: (payload: RegisterPayload) =>
    request<LoginResult>(ENDPOINTS.auth.register, { method: 'POST', body: payload }),
  registerTeacher: (payload: TeacherRegisterPayload) =>
    request<TeacherRegisterResult>(ENDPOINTS.auth.registerTeacher, { method: 'POST', body: payload }),
}

export const demoApi = {
  login: () => request<LoginResult>(ENDPOINTS.demo.login, { method: 'POST' }),
}

export const assignmentApi = {
  list: (query: { status?: string; classId?: string; keyword?: string } = {}) =>
    request<Assignment[]>(ENDPOINTS.assignments.list, { query }),
  detail: (id: string) => request<Assignment>(ENDPOINTS.assignments.detail(id)),
  create: (payload: Partial<Assignment>) =>
    request<Assignment>(ENDPOINTS.assignments.create, { method: 'POST', body: payload, timeoutMs: 90000 }),
  batch: (assignment: Partial<Assignment>, classIds: string[]) =>
    request<Assignment[]>('/assignments/batch', { method: 'POST', body: { assignment, classIds }, timeoutMs: 90000 }),
  update: (id: string, payload: Partial<Assignment>) =>
    request<Assignment>(ENDPOINTS.assignments.update(id), { method: 'PATCH', body: payload, timeoutMs: 90000 }),
  publish: (id: string) =>
    request<{ ok: boolean }>(ENDPOINTS.assignments.publish(id), { method: 'POST' }),
  uploadReferenceImage: (file: File) =>
    upload<{ url: string }>(ENDPOINTS.assignments.uploadReferenceImage, file),
  extractReferenceImage: (referenceImage: string) =>
    request<{ columns: string[]; rows: string[][]; warnings: string[] }>(ENDPOINTS.assignments.extractReferenceImage, {
      method: 'POST', query: { reference_image: referenceImage },
    }),
  previewReferenceSql: (sql: string, fixtures: string[] = []) =>
    request<QueryResult>(ENDPOINTS.assignments.previewReferenceSql, {
      method: 'POST', body: { sql, fixtures }, timeoutMs: 90000,
    }),
}

export const submissionApi = {
  create: (payload: { assignmentId: string; sqlText: string; fileName?: string; requestId?: string }) =>
    request<Submission>(ENDPOINTS.submissions.create, { method: 'POST', body: payload }),
  list: (query: { assignmentId?: string; classId?: string; status?: string; keyword?: string; page?: number; pageSize?: number } = {}) =>
    request<Paged<Submission>>(ENDPOINTS.submissions.list, { query }),
  detail: (id: string) => request<Submission>(ENDPOINTS.submissions.detail(id)),
  scores: () => request<Record<string, { score: number; passed: boolean }>>('/submissions/scores/mine'),
  myList: () => request<Submission[]>(ENDPOINTS.submissions.list, { query: { mine: true } }),
  review: (id: string, payload: { score: number; comment: string; status?: string }) =>
    request<Submission>(ENDPOINTS.submissions.review(id), { method: 'PATCH', body: payload }),
}

export const sandboxApi = {
  createSession: (assignmentId: string) =>
    request<SandboxSession>(ENDPOINTS.sandbox.createSession, { method: 'POST', body: { assignmentId } }),
  execute: (sessionId: string, sql: string) =>
    request<ExecuteResult>(ENDPOINTS.sandbox.execute(sessionId), { method: 'POST', body: { sql }, timeoutMs: 75000 }),
}

export const gradingApi = {
  retry: (id: string) => request<GradingTask>(`/grading/tasks/retry/${id}`, { method: 'POST' }),
  create: (submissionId: string) =>
    request<GradingTask>(ENDPOINTS.grading.create, { method: 'POST', body: { submissionId } }),
  detail: (taskId: string) => request<GradingTask>(ENDPOINTS.grading.detail(taskId)),
}

export const exportApi = {
  create: (payload: Pick<ExportJob, 'scope' | 'format'> & { ids: string[]; content?: ExportJob['content'] }) =>
    request<ExportJob>(ENDPOINTS.exports.create, { method: 'POST', body: payload }),
  detail: (jobId: string) => request<ExportJob>(ENDPOINTS.exports.detail(jobId)),
  history: () => request<ExportJob[]>(ENDPOINTS.exports.list),
  /** 带鉴权下载，替代 window.open */
  download: (jobId: string, filename: string) =>
    download(ENDPOINTS.exports.download(jobId), filename),
}

export const statsApi = {
  dashboard: () => request<DashboardStats>(ENDPOINTS.stats.dashboard),
}

export const classApi = {
  management: () => request<ManagedClass[]>(ENDPOINTS.classes.management),
  list: () => request<ClassInfo[]>(ENDPOINTS.classes.list),
  create: (name: string) => request<ClassInfo>(ENDPOINTS.classes.list, { method: 'POST', body: { name } }),
  assign: (id: string, teacher: string) => request('/classes/' + id + '/teacher/' + teacher, { method: 'PUT' }),
  close: (id: string) => request(ENDPOINTS.classes.invite(id), { method: 'DELETE' }),
  invite: (room: ClassInfo, days: number) => request<{ inviteCode: string }>(ENDPOINTS.classes.invite(room.id), {
    method: 'POST', query: { days }, body: room.inviteCode ? { inviteCode: room.inviteCode } : undefined,
  }),
  available: () => request<ClassOption[]>(ENDPOINTS.classes.available),
    join: (inviteCode: string, classId: string) =>
      request<User>(ENDPOINTS.classes.join, { method: 'POST', body: { inviteCode, classId } }),
  students: (classId: string) => request<StudentRow[]>(ENDPOINTS.classes.students(classId)),
}

export const userApi = {
  list: (query: { keyword?: string; role?: string; classId?: string } = {}) =>
    request<ManagedUser[]>(ENDPOINTS.users.list, { query }),
  detail: (id: string) => request<ManagedUser>(ENDPOINTS.users.detail(id)),
  create: (payload: ManagedUserInput) =>
    request<ManagedUser>(ENDPOINTS.users.list, { method: 'POST', body: payload }),
  update: (id: string, payload: ManagedUserInput) =>
    request<ManagedUser>(ENDPOINTS.users.detail(id), { method: 'PATCH', body: payload }),
  remove: (id: string) => request<void>(ENDPOINTS.users.detail(id), { method: 'DELETE' }),
  approveTeacher: (id: string) =>
    request<ManagedUser>(ENDPOINTS.users.detail(id) + '/approve-teacher', { method: 'POST' }),
}

export const settingsApi = {
  get: () => request<SystemSettings>(ENDPOINTS.settings.get),
  update: (payload: SystemSettings) =>
    request<SystemSettings>(ENDPOINTS.settings.update, { method: 'PUT', body: payload }),
}
