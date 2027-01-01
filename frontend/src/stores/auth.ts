import { computed, reactive } from 'vue'
import type { LoginPayload, LoginResult, RegisterPayload, User } from '../types'
import { authApi, demoApi } from '../api'
import { AUTH_EXPIRED_EVENT, getToken, setToken } from '../api/http'

const USER_KEY = 'sqlhw_user'

function readUser(): User | null {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY) ?? 'null')
  } catch {
    return null
  }
}

const state = reactive<{ user: User | null; loading: boolean; ready: boolean }>({
  user: readUser(),
  loading: false,
  ready: false,
})

let bootstrapPromise: Promise<void> | null = null

function clearSession() {
  state.user = null
  setToken('')
  localStorage.removeItem(USER_KEY)
}

window.addEventListener(AUTH_EXPIRED_EVENT, () => {
  state.user = null
})

export function useAuth() {
  const isLoggedIn = computed(() => Boolean(state.user))
  const isTeacher = computed(() => state.user?.role === 'teacher')
  const isPlatformAdmin = computed(() => state.user?.role === 'admin' && state.user.platformAdmin)

  /** 启动时用后端校验本地 token，避免伪造 localStorage 直接进门 */
  async function runBootstrap() {
    if (!getToken()) {
      state.user = null
      state.ready = true
      return
    }
    try {
      const user = await authApi.me()
      state.user = user
      localStorage.setItem(USER_KEY, JSON.stringify(user))
    } catch {
      clearSession()
    } finally {
      state.ready = true
    }
  }

  function bootstrap() {
    if (state.ready) return Promise.resolve()
    if (!bootstrapPromise) {
      bootstrapPromise = runBootstrap().finally(() => {
        bootstrapPromise = null
      })
    }
    return bootstrapPromise
  }

  async function authenticate(request: () => Promise<LoginResult>) {
    state.loading = true
    try {
      const { user, token } = await request()
      setToken(token)
      state.user = user
      localStorage.setItem(USER_KEY, JSON.stringify(user))
      return user
    } finally {
      state.loading = false
    }
  }

  function updateUser(patch: Partial<User>) {
    if (!state.user) return
    state.user = { ...state.user, ...patch }
    localStorage.setItem(USER_KEY, JSON.stringify(state.user))
  }

  return {
    state,
    isLoggedIn,
    isTeacher,
    isPlatformAdmin,
    hasToken: () => Boolean(getToken()),
    bootstrap,
    login: (payload: LoginPayload) => authenticate(() => authApi.login(payload)),
    register: (payload: RegisterPayload) => authenticate(() => authApi.register(payload)),
    loginDemo: () => authenticate(demoApi.login),
    logout: clearSession,
    updateUser,
  }
}
