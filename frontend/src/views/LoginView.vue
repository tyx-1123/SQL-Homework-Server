<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'
import { authApi } from '../api'
import InviteInput from '../components/InviteInput.vue'
import type { RegisterPayload } from '../types'

const router = useRouter()
const route = useRoute()
const { login, register, loginDemo, state } = useAuth()

const account = ref('')
const password = ref('')
const error = ref('')
const notice = ref('')
const teacherRegistering = ref(false)
const showDemo = import.meta.env.DEV
const mode = ref<'login' | 'register-student' | 'register-teacher'>('login')
const form = reactive<RegisterPayload>({ account: '', name: '', studentNo: '', inviteCode: '', password: '' })
const confirmPassword = ref('')

function showRegister(kind: 'student' | 'teacher') {
  error.value = ''
  notice.value = ''
  mode.value = kind === 'student' ? 'register-student' : 'register-teacher'
}

async function handleRegister() {
  error.value = ''
  if (form.password !== confirmPassword.value) { error.value = '两次输入的密码不一致'; return }
  try {
    await register({ ...form, account: form.account.trim(), name: form.name.trim(), studentNo: form.studentNo.trim() })
    router.push('/student/assignments')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建账户失败'
  }
}

async function handleTeacherRegister() {
  error.value = ''
  notice.value = ''
  if (form.password !== confirmPassword.value) { error.value = '两次输入的密码不一致'; return }
  teacherRegistering.value = true
  try {
    await authApi.registerTeacher({ account: form.account.trim(), name: form.name.trim(), password: form.password })
    account.value = form.account.trim()
    password.value = ''
    mode.value = 'login'
    notice.value = '教师账号已提交注册，请等待平台管理员审核后登录。'
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建账户失败'
  } finally {
    teacherRegistering.value = false
  }
}

async function handleLogin() {
  error.value = ''
  notice.value = ''
  if (!account.value.trim() || !password.value) {
    error.value = '请输入账号和密码'
    return
  }
  try {
    await login({ account: account.value.trim(), password: password.value })
    const redirect = route.query.redirect as string | undefined
    router.push(redirect ?? '/')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '登录失败'
  }
}

async function handleDemo() {
  error.value = ''
  try {
    await loginDemo()
    router.push('/student/assignments')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '演示入口不可用'
  }
}
</script>

<template>
  <div class="login-wrap">
    <section class="login-hero">
      <div class="row" style="gap: 12px">
        <span class="brand-mark" style="width: 36px; height: 36px">SQL</span>
        <strong style="font-size: 15px; letter-spacing: 1px">SQL 作业判研平台</strong>
      </div>
      <h1>AI 辅助判研 MySQL 作业<br />学生提交，教师复核，一键导出</h1>
      <p>基于 LangGraph 完成 SQL 静态审查、题目符合性核对、沙箱执行与结果图片比对，四阶段结论全程可追溯。</p>
      <div class="login-points">
        <div class="login-point"><span class="dot" />三栏式在线 SQL 编辑器，支持运行全文和选中语句</div>
        <div class="login-point"><span class="dot" />AI 判研报告分阶段展示，教师可人工改判</div>
        <div class="login-point"><span class="dot" />按作业 / 班级 / 学期导出成绩单（Excel / ZIP）</div>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-card">
        <h2>{{ mode === 'login' ? '登录' : mode === 'register-student' ? '创建学生账户' : '教师注册' }}</h2>
        <div class="sub">{{ mode === 'login' ? '使用学生、教师或平台管理员账号登录' : mode === 'register-student' ? '填写教师提供的邀请码，注册后自动加入班级。' : '注册后由平台管理员审核，审核通过即可登录并创建班级。' }}</div>

        <template v-if="mode === 'login'">
        <div class="field">
          <label class="field-label">账号</label>
          <input v-model="account" class="input" placeholder="学号 / 登录账号" autocomplete="username" @keyup.enter="handleLogin" />
        </div>
        <div class="field">
          <label class="field-label">密码</label>
          <input v-model="password" type="password" class="input" placeholder="请输入密码" autocomplete="current-password" @keyup.enter="handleLogin" />
        </div>

        <div v-if="error" class="login-error">{{ error }}</div>
        <div v-if="notice" class="login-notice">{{ notice }}</div>

        <button class="btn btn-primary" style="width: 100%; justify-content: center" :disabled="state.loading" @click="handleLogin">
          {{ state.loading ? '登录中…' : '登 录' }}
        </button>

        <button v-if="showDemo" class="btn" style="width: 100%; justify-content: center; margin-top: 10px" :disabled="state.loading" @click="handleDemo">进入演示工作台</button>

        <div class="demo-hint">忘记密码请联系平台管理员重置。</div>
        <button class="btn btn-ghost" style="width: 100%; justify-content: center; margin-top: 12px" @click="showRegister('student')">学生注册</button>
        <button class="btn btn-ghost" style="width: 100%; justify-content: center; margin-top: 6px" @click="showRegister('teacher')">教师注册</button>
        </template>

        <form v-else @submit.prevent="mode === 'register-student' ? handleRegister() : handleTeacherRegister()">
          <label class="field"><span class="field-label">登录账号</span><input v-model="form.account" class="input" required minlength="3" maxlength="64" pattern="[A-Za-z0-9_.-]+" autocomplete="username" placeholder="字母、数字、下划线、点或连字符" /></label>
          <label class="field"><span class="field-label">姓名</span><input v-model="form.name" class="input" required maxlength="64" /></label>
          <template v-if="mode === 'register-student'">
            <label class="field"><span class="field-label">学号</span><input v-model="form.studentNo" class="input" required maxlength="32" /></label>
            <InviteInput v-model="form.inviteCode" />
          </template>
          <label class="field"><span class="field-label">密码</span><input v-model="form.password" type="password" class="input" required minlength="8" maxlength="128" autocomplete="new-password" /></label>
          <label class="field"><span class="field-label">确认密码</span><input v-model="confirmPassword" type="password" class="input" required minlength="8" maxlength="128" autocomplete="new-password" /></label>
          <div v-if="error" class="login-error">{{ error }}</div>
          <button type="submit" class="btn btn-primary" style="width: 100%; justify-content: center" :disabled="state.loading || teacherRegistering">{{ state.loading || teacherRegistering ? '创建中…' : mode === 'register-student' ? '创建账户并加入班级' : '提交教师注册' }}</button>
          <button type="button" class="btn btn-ghost" style="width: 100%; justify-content: center; margin-top: 10px" @click="mode = 'login'; error = ''">返回登录</button>
        </form>
      </div>
    </section>
  </div>
</template>
