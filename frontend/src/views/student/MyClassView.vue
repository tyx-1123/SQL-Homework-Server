<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { assignmentApi, authApi, periodApi } from '../../api'
import JoinClassForm from '../../components/JoinClassForm.vue'
import { useAuth } from '../../stores/auth'
import type { Assignment, Period } from '../../types'

const { state, updateUser } = useAuth()
const studentId = state.user?.id
const loading = ref(true)
const error = ref('')
const joined = ref(false)
const assignments = ref<Assignment[]>([])
const periods = ref<Period[]>([])
const assignmentError = ref(false)
const periodError = ref(false)

const sections = computed(() => [
  {
    title: '平时作业', path: '/student/assignments', failed: assignmentError.value,
    icon: 'M8 4H5v17h14V4h-3M9 3h6v4H9zM9 12h6M9 16h4',
    items: assignments.value.map(a => {
      const closed = a.status === 'closed' || (a.deadline && Date.parse(a.deadline.replace(' ', 'T')) < Date.now())
      return {
        id: a.id, title: a.title, to: '/student/assignments/' + a.id,
        detail: a.deadline ? a.deadline + ' 截止' : '未设置截止时间',
        label: a.submitted ? '已提交' : closed ? '已截止' : '待提交',
        tone: a.submitted ? 'ok' : closed ? 'muted' : 'warn',
      }
    }),
  },
  {
    title: '大作业', path: '/student/projects', failed: periodError.value,
    icon: 'M3 6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18',
    items: periods.value.map(p => ({
      id: p.id, title: p.name, to: { path: '/student/projects', query: { periodId: p.id } },
      detail: '综合实践报告 · ' + p.deadline.replace('T', ' ').slice(0, 16) + ' 截止',
      label: { open: '进行中', closed: '已截止', upcoming: '未开始' }[p.phase],
      tone: { open: 'info', closed: 'muted', upcoming: 'warn' }[p.phase],
    })),
  },
])

async function refresh(afterJoin = false) {
  loading.value = true
  error.value = ''
  joined.value = afterJoin
  try {
    const user = await authApi.me()
    if (state.user?.id !== studentId || user.id !== studentId) return
    updateUser(user)
    if (!user.classId) return
    const [work, reports] = await Promise.allSettled([assignmentApi.list(), periodApi.list()])
    if (state.user?.id !== studentId || state.user.classId !== user.classId) return
    assignmentError.value = work.status === 'rejected'
    periodError.value = reports.status === 'rejected'
    assignments.value = work.status === 'fulfilled' ? work.value.filter(a => a.classId === user.classId) : []
    periods.value = reports.status === 'fulfilled' ? reports.value.filter(p => p.classId === user.classId) : []
  } catch (e) {
    error.value = e instanceof Error ? e.message : '班级信息加载失败'
  } finally {
    loading.value = false
  }
}
onMounted(() => refresh())
</script>

<template>
  <div class="class-page">
    <header class="card class-banner">
      <div class="banner-copy">
        <span v-if="state.user?.className" class="tag ok" role="status">{{ joined ? '加入成功' : '已入班' }}</span>
        <h2>{{ state.user?.className || '我的班级' }}</h2>
        <div class="identity">
          <span>姓名 <strong>{{ state.user?.name }}</strong></span>
          <span>学号 <strong>{{ state.user?.studentNo || '—' }}</strong></span>
        </div>
      </div>
      <svg class="class-art" viewBox="0 0 350 180" fill="none" aria-hidden="true">
        <g stroke="#a5b4fc" stroke-width="2" stroke-dasharray="5 5">
          <path d="M38 100h58V55h72m55 70h61V68h52"/>
        </g>
        <g stroke="#a5b4fc" stroke-width="2" fill="white">
          <rect x="13" y="76" width="60" height="48" rx="7"/>
          <rect x="267" y="42" width="65" height="52" rx="7"/>
          <path d="M13 91h60m-40 0v33m-20-17h60m194-48h65m-45 0v35m-20-17h65"/>
        </g>
        <g stroke="#6366f1" stroke-width="2.5">
          <path fill="#c7d2fe" d="M119 49v82a58 20 0 0 0 116 0V49"/>
          <path fill="#e0e7ff" d="M119 49v41a58 20 0 0 0 116 0V49"/>
          <ellipse cx="177" cy="49" rx="58" ry="20" fill="#fff"/>
          <path stroke-linecap="round" d="M138 81l6 2m-6 39 6 2"/>
        </g>
      </svg>
      <button class="btn" :disabled="loading" @click="refresh()">
        <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
          <path d="M20 4v6h-6M20 10a8 8 0 1 0-1 6"/>
        </svg>刷新
      </button>
    </header>

    <p v-if="error" class="card message" role="alert">{{ error }}</p>
    <div v-else-if="loading" class="card message">加载中…</div>
    <template v-else-if="state.user?.className">
      <div class="course-grid">
        <section v-for="section in sections" :key="section.path" class="card course">
          <header class="row">
            <span class="course-icon">
              <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
                <path :d="section.icon" />
              </svg>
            </span>
            <h3>{{ section.title }}</h3>
            <span v-if="!section.failed" class="muted">共 {{ section.items.length }} 项</span>
          </header>
          <div v-if="section.failed" class="message">加载失败，请刷新重试。</div>
          <div v-else-if="!section.items.length" class="message">
            <svg viewBox="0 0 24 24" width="48" height="48" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round" aria-hidden="true">
              <path :d="section.icon" />
            </svg>
            暂无{{ section.title }}
          </div>
          <div v-else class="task-list">
            <router-link v-for="item in section.items.slice(0, 5)" :key="item.id" :to="item.to" class="task">
              <div>
                <strong>{{ item.title }}</strong>
                <div class="muted small">{{ item.detail }}</div>
              </div>
              <span class="tag" :class="item.tone">{{ item.label }}</span>
            </router-link>
          </div>
          <router-link class="btn course-link" :to="section.path">查看{{ section.title }}<span aria-hidden="true">→</span></router-link>
        </section>
      </div>
      <p class="small muted">如需转班，请联系教师或平台管理员。</p>
    </template>
    <div v-else class="card enrollment">
      <JoinClassForm @joined="refresh(true)" />
    </div>
  </div>
</template>

<style scoped>
.class-page { min-height: 100%; display: flex; flex-direction: column; gap: 18px; container-type: inline-size; }
.class-banner {
  position: relative; display: flex; align-items: center; justify-content: space-between; gap: 14px;
  padding: clamp(20px, 3cqw, 40px); min-height: clamp(170px, 23vh, 260px);
  background: linear-gradient(110deg, #fff 28%, #eef2ff 74%, #e0e7ff);
}
.banner-copy { min-width: 0; overflow-wrap: anywhere; z-index: 1; }
.class-banner h2 { margin: 8px 0; font-size: clamp(24px, 2.4cqw, 34px); line-height: 1.35; }
.class-banner .btn { align-self: flex-start; z-index: 1; }
.class-art { position: absolute; right: 11%; width: 31%; height: 90%; }
.identity { display: flex; flex-wrap: wrap; gap: 4px 26px; color: var(--muted); }
.identity strong { margin-left: 6px; color: var(--ink-2); font-weight: 500; }
.course-grid { display: grid; gap: 18px; grid-template-columns: minmax(0, 1fr); }
.course { display: flex; flex-direction: column; padding: clamp(18px, 2cqw, 30px); }
.course header { padding-bottom: 18px; border-bottom: 1px solid var(--line); }
.course h3 { font-size: 18px; flex: 1; }
.course-icon { width: 40px; height: 40px; display: grid; place-items: center; border-radius: 10px; background: var(--primary-soft); color: var(--primary); }
.course:last-child .course-icon { background: #e0f7f4; color: #087e75; }
.task-list { flex: 1; padding-bottom: 18px; }
.task { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 15px 0; overflow-wrap: anywhere; }
.task + .task { border-top: 1px solid var(--line); }
.task:hover strong { color: var(--primary); }
.task .small { margin-top: 3px; }
.course-link { justify-content: center; background: var(--primary-soft); color: var(--primary); border-color: transparent; font-weight: 600; }
.course-link:hover { background: #e0e7ff; }
.message, .enrollment { flex: 1; display: flex; align-items: center; justify-content: center; }
.message { color: var(--muted); flex-direction: column; gap: 14px; padding: 40px 0; }
.message svg { color: #b1bdd3; }
.enrollment :deep(.join-card) { width: 100%; border: 0; box-shadow: none; }
@media (max-height: 850px) {
  .class-page { gap: 12px; }
  .class-banner { min-height: 140px; padding: 16px 24px; }
  .class-banner h2 { margin: 4px 0; font-size: 25px; }
  .course { padding: 16px 20px; }
  .course header { padding-bottom: 12px; }
  .task { padding: 9px 0; }
  .task-list { padding-bottom: 10px; }
}
@container (min-width: 760px) {
  .banner-copy { max-width: 54%; }
}
@container (max-width: 759px) {
  .class-art { display: none; }
  .class-banner { min-height: auto; padding: 18px; }
  .class-banner h2 { font-size: 22px; }
}
@container (max-width: 410px) {
  .identity { flex-direction: column; }
  .class-banner .btn { padding: 6px 10px; }
  .course { padding: 16px; }
  .course h3 { font-size: 16px; }
}
</style>
