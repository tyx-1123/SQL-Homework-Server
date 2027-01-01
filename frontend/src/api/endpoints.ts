/**
 * 所有后端地址与接口路径的唯一出口。
 * 换环境只改 .env，不改业务代码。
 * 模型服务与 SQL 执行器只允许后端访问，前端不持有它们的地址和密钥。
 */
export const API_BASE = import.meta.env.VITE_API_BASE_URL ?? '/api/v1'

/** 业务后端（FastAPI） */
export const ENDPOINTS = {
  projects: '/projects',
  auth: {
    login: '/auth/login',
    me: '/auth/me',
    register: '/auth/register',
    registerTeacher: '/auth/register/teacher',
  },
  demo: { login: '/demo/login' },
  assignments: {
    list: '/assignments',
    detail: (id: string) => `/assignments/${id}`,
    create: '/assignments',
    update: (id: string) => `/assignments/${id}`,
    publish: (id: string) => `/assignments/${id}/publish`,
    uploadReferenceImage: '/assignments/reference-image',
    extractReferenceImage: '/assignments/reference-image/extract',
    previewReferenceSql: '/assignments/reference-sql/preview',
  },
  submissions: {
    create: '/submissions',
    list: '/submissions',
    detail: (id: string) => `/submissions/${id}`,
    review: (id: string) => `/submissions/${id}/review`,
  },
  sandbox: {
    createSession: '/sandbox/sessions',
    execute: (id: string) => `/sandbox/sessions/${id}/execute`,
    destroy: (id: string) => `/sandbox/sessions/${id}`,
  },
  grading: {
    create: '/grading/tasks',
    detail: (id: string) => `/grading/tasks/${id}`,
  },
  exports: {
    create: '/exports',
    list: '/exports',
    detail: (id: string) => `/exports/${id}`,
    download: (id: string) => `/exports/${id}/download`,
  },
  stats: {
    dashboard: '/stats/dashboard',
    assignment: (id: string) => `/stats/assignments/${id}`,
  },
  classes: {
    list: '/classes',
    management: '/classes/management',
    invite: (id: string) => `/classes/${id}/invite`,
    available: '/classes/available',
    join: '/classes/join',
    students: (id: string) => `/classes/${id}/students`,
  },
  users: {
    list: '/users',
    detail: (id: string) => `/users/${id}`,
  },
  settings: {
    get: '/settings',
    update: '/settings',
  },
} as const
