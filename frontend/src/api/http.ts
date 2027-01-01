import { API_BASE } from './endpoints'

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.status = status
  }
}

const TOKEN_KEY = 'sqlhw_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) ?? ''
}

export function setToken(token: string): void {
  if (token) localStorage.setItem(TOKEN_KEY, token)
  else localStorage.removeItem(TOKEN_KEY)
}

/** token 失效时由 http 层统一清理，并通知外层跳转登录 */
export const AUTH_EXPIRED_EVENT = 'sqlhw:auth-expired'

function expireSession() {
  setToken('')
  localStorage.removeItem('sqlhw_user')
  window.dispatchEvent(new CustomEvent(AUTH_EXPIRED_EVENT))
}

interface RequestOptions {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  body?: unknown
  query?: Record<string, string | number | boolean | undefined>
  headers?: Record<string, string>
  timeoutMs?: number
}

export async function upload<T>(path: string, file: File | undefined, fields: Record<string, string | string[]> = {}, fileKey = 'file'): Promise<T> {
  const body = new FormData()
  if (file) body.append(fileKey, file)
  for (const [key, value] of Object.entries(fields)) {
    if (Array.isArray(value)) value.forEach(item => body.append(key, item))
    else body.append(key, value)
  }
  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let response: Response
  try {
    response = await fetch(buildUrl(path, undefined), { method: 'POST', headers, body })
  } catch {
    throw new ApiError('无法连接服务器，请检查网络', 0)
  }
  if (response.status === 401) {
    expireSession()
    throw new ApiError('登录已过期，请重新登录', 401)
  }
  const data = await response.json()
  if (!response.ok) throw new ApiError(typeof data.detail === 'string' ? data.detail : '请检查上传的文件和表单内容', response.status)
  return data as T
}

function buildUrl(path: string, query: RequestOptions['query']): string {
  const url = new URL(API_BASE.replace(/\/$/, '') + path, window.location.origin)
  if (query) {
    Object.entries(query).forEach(([key, value]) => {
      if (value !== undefined && value !== '') url.searchParams.set(key, String(value))
    })
  }
  return url.toString()
}

async function send(path: string, options: RequestOptions, responseType: 'json' | 'blob') {
  const { method = 'GET', body, query, headers, timeoutMs = 30000 } = options
  const finalHeaders: Record<string, string> = { ...headers }
  const token = getToken()
  if (token) finalHeaders.Authorization = `Bearer ${token}`
  if (body !== undefined) finalHeaders['Content-Type'] = 'application/json'

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)

  let response: Response
  try {
    response = await fetch(buildUrl(path, query), {
      method,
      headers: finalHeaders,
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: controller.signal,
    })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') {
      throw new ApiError('请求超时，请稍后重试', 408)
    }
    throw new ApiError('无法连接服务器，请检查网络', 0)
  } finally {
    clearTimeout(timer)
  }

  if (response.status === 401) {
    expireSession()
    throw new ApiError('登录已过期，请重新登录', 401)
  }

  if (!response.ok) {
    let message = `请求失败（${response.status}）`
    try {
      const data = await response.json()
      message = Array.isArray(data.detail)
        ? data.detail.map((item: {msg: string}) => item.msg).join('，')
        : data.message ?? data.detail ?? data.error ?? message
    } catch {
      /* 非 JSON 响应保持默认文案 */
    }
    throw new ApiError(message, response.status)
  }

  if (responseType === 'blob') return response.blob()
  if (response.status === 204) return undefined
  return response.json()
}

/** 统一请求封装：鉴权头、JSON 序列化、错误规整都在这里 */
export function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return send(path, options, 'json') as Promise<T>
}

/** 需要鉴权的文件下载：前端不能再用 window.open，否则带不上 token */
export async function download(path: string, filename: string): Promise<void> {
  const blob = (await send(path, { timeoutMs: 120000 }, 'blob')) as Blob
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
