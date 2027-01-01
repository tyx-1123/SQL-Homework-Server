<script setup lang="ts">
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuth } from '../stores/auth'

const route = useRoute()
const router = useRouter()
const { state, isTeacher, isPlatformAdmin, logout } = useAuth()

const title = computed(() => (route.meta.title as string) ?? 'SQL 作业判研平台')

const studentNav = [
  { to: '/student/classes', icon: '🏫', label: '我的班级' },
  { to: '/student/attendance', icon: '🗓️', label: '课堂签到' },
  { to: '/student/resources', icon: '📚', label: '教学资源' },
  { to: '/student/assignments', icon: '📋', label: '平时作业' },
  { to: '/student/projects', icon: '📘', label: '大作业' },
  { to: '/student/submissions', icon: '🗂️', label: '提交记录' },
  { to: '/student/grades', icon: '📊', label: '成绩与导出' },
]

const teacherNav = [
  { to: '/admin/dashboard', icon: '🏠', label: '工作台' },
  { to: '/admin/attendance', icon: '🗓️', label: '课堂签到' },
  { to: '/admin/resources', icon: '📚', label: '教学资源' },
  { to: '/admin/assignments', icon: '📝', label: '作业管理' },
  { to: '/admin/reviews', icon: '✅', label: '提交批阅' },
  { to: '/admin/projects', icon: '📘', label: '大作业管理' },
  { to: '/admin/exports', icon: '📤', label: '导出中心' },
  { to: '/admin/students', icon: '👥', label: '学生与班级' },
  { to: '/admin/stats', icon: '📈', label: '统计报表' },
]

const adminNav = [
  { to: '/admin/operations', icon: '🏠', label: '运行状态' },
  { to: '/admin/users', icon: '🔐', label: '用户管理' },
  { to: '/admin/classes', icon: '🏫', label: '班级分配' },
  { to: '/admin/settings', icon: '⚙️', label: '系统设置' },
]

const nav = computed(() => isPlatformAdmin.value ? adminNav : isTeacher.value ? teacherNav : studentNav)
const displayName = computed(() =>
  isPlatformAdmin.value && state.user?.name === '任课教师' ? '平台管理员' : state.user?.name)

function handleLogout() {
  logout()
  router.push('/login')
}
</script>

<template>
  <div class="app-shell" :class="{ 'class-shell': route.meta.classShell || isPlatformAdmin || route.path === '/admin/projects' || route.name === 'admin-exports' || route.name === 'student-classes' || route.name === 'admin-assignments' }">
    <aside class="sidebar">
      <div class="brand">
        <span class="brand-mark">SQL</span>
        <span>作业判研平台</span>
      </div>

      <div class="nav-group">
        <div class="nav-group-title">{{ isPlatformAdmin ? '平台管理' : isTeacher ? '教师端' : '学生端' }}</div>
        <router-link v-for="item in nav" :key="item.to" :to="item.to" class="nav-item">
          <span class="nav-icon">{{ item.icon }}</span>
          <span>{{ item.label }}</span>
        </router-link>
      </div>

    </aside>

    <div class="main">
      <header class="topbar">
        <div class="row">
          <strong style="font-size: 15px">{{ title }}</strong>
          <span v-if="isPlatformAdmin" class="tag info">管理员</span>
          <span v-else-if="isTeacher" class="tag info">教师</span>
          <span v-else class="tag muted">学生</span>
        </div>
        <div class="user-chip">
          <div class="avatar">{{ displayName?.slice(0, 1) ?? '?' }}</div>
          <div class="small">
            <div style="font-weight: 600">{{ displayName }}</div>
            <div class="muted">
              {{ isPlatformAdmin ? '平台管理员账号' : isTeacher ? '教师账号' : state.user?.studentNo }}
            </div>
          </div>
          <button class="btn btn-ghost btn-sm" @click="handleLogout">退出</button>
        </div>
      </header>

      <main class="content">
        <router-view v-if="state.user" :key="`${state.user.id}:${route.path}`" />
      </main>
    </div>
  </div>
</template>

<style scoped>
.sidebar { overflow-y: auto; }
@media (max-width: 760px) {
  .class-shell { flex-direction: column; }
  .class-shell .sidebar { width: 100%; flex: none; padding: 6px 10px; }
  .class-shell .brand, .class-shell .nav-group-title { display: none; }
  .class-shell .nav-group { display: flex; overflow-x: auto; margin: 0; }
  .class-shell .nav-item { flex: 1 0 auto; padding: 8px; justify-content: center; }
  .class-shell .main { min-height: 0; }
  .class-shell .content { padding: 12px; }
  .class-shell .topbar { padding: 0 12px; }
  .class-shell .user-chip .small { max-width: 26vw; overflow: hidden; white-space: nowrap; }
}
@media (max-width: 540px) {
  .class-shell .nav-icon, .class-shell .avatar, .class-shell .topbar .tag { display: none; }
  .class-shell .nav-item { padding: 7px 5px; font-size: 12px; }
}
</style>
