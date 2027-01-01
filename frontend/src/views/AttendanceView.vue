<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { attendanceApi, classApi } from '../api'
import { useAuth } from '../stores/auth'
import type { Attendance, AttendanceEntry, ClassInfo } from '../types'

const { isTeacher, state } = useAuth()
const rooms = ref<ClassInfo[]>([])
const sessions = ref<Attendance[]>([])
const filter = ref('')
const creating = ref(false)
const classId = ref('')
const title = ref('')
const minutes = ref(10)
const code = ref('')
const revealed = ref('')
const answers = ref<Record<string, string>>({})
const validCode = (value?: string) => /^[0-9]{4,8}$/.test(value || '')
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const loadError = ref('')
const notice = ref('')
const expanded = ref('')
const roster = ref<AttendanceEntry[]>([])
const missingOnly = ref(false)
const visible = computed(() => sessions.value.filter(s => !filter.value || s.classId === filter.value)
  .sort((a, b) => Number(b.active) - Number(a.active)))
const students = computed(() => roster.value.filter(s => !missingOnly.value || !s.signedAt))
let timer: number
let sequence = 0

function openForm() {
  classId.value = filter.value || rooms.value[0]?.id || ''
  title.value = code.value = ''
  notice.value = error.value = ''
  creating.value = true
}

async function refresh(manual = false) {
  const current = ++sequence
  if (manual) loading.value = true
  try {
    const [items, classes, entries] = await Promise.all([
      attendanceApi.list(),
      isTeacher.value && manual ? classApi.list() : null,
      expanded.value && isTeacher.value ? attendanceApi.roster(expanded.value) : [],
    ])
    if (current !== sequence) return
    sessions.value = items
    if (revealed.value && !items.some(s => s.id === revealed.value && s.active)) revealed.value = ''
    for (const id of Object.keys(answers.value)) {
      if (!items.some(s => s.id === id && s.active && !s.signedAt)) delete answers.value[id]
    }
    if (classes) rooms.value = classes
    roster.value = entries
    loadError.value = ''
    if (manual) error.value = ''
  } catch (e) {
    if (current !== sequence) return
    if (expanded.value) {
      expanded.value = ''
      roster.value = []
    }
    loadError.value = e instanceof Error ? e.message : '加载签到失败'
  } finally {
    if (current === sequence) loading.value = false
  }
}

onMounted(() => {
  refresh(true)
  timer = window.setInterval(() => {
    if (!document.hidden && !busy.value && !loading.value) refresh()
  }, 10000)
})
onUnmounted(() => { window.clearInterval(timer); sequence++ })

function toggleRoster(id: string) {
  expanded.value = expanded.value === id ? '' : id
  missingOnly.value = false
  roster.value = []
  refresh(true)
}

async function act(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try {
    await action()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '操作失败'
  } finally {
    await refresh()
    busy.value = false
  }
}

function start() {
  act(async () => {
    const result = await attendanceApi.start({
      classId: classId.value, title: title.value.trim(), minutes: minutes.value, code: code.value,
    })
    code.value = revealed.value = ''
    creating.value = false
    filter.value = classId.value
    expanded.value = result.id
    roster.value = []
    missingOnly.value = false
    notice.value = '签到已发起，请将签到码告知本班学生。'
  })
}

function sign(item: Attendance) {
  act(async () => {
    const result = await attendanceApi.sign(item.id, answers.value[item.id])
    delete answers.value[item.id]
    item.signedAt = result.signedAt
    notice.value = '签到成功 · ' + result.signedAt.replace('T', ' ')
  })
}

function close(item: Attendance) {
  if (!window.confirm('确定提前结束「' + item.title + '」？结束后学生将无法签到。')) return
  act(async () => {
    await attendanceApi.close(item.id)
    notice.value = '本次签到已结束。'
  })
}
</script>

<template>
  <div class="course-page">
    <header class="page-head">
      <div>
        <h1 class="page-title">课堂签到</h1>
        <p class="page-sub">{{ isTeacher ? '设置签到码，发起限时签到并导出签到表。' : '请在截止时间前输入老师公布的签到码。' }}</p>
      </div>
      <div class="toolbar">
        <button class="btn" :disabled="loading || busy" @click="refresh(true)">刷新</button>
        <button v-if="isTeacher" class="btn btn-primary" :disabled="busy || creating || !rooms.length" @click="openForm">发起签到</button>
      </div>
    </header>
    <form v-if="creating" class="card card-pad compose" @submit.prevent="start">
      <div class="form-grid">
        <label class="field"><span class="field-label">签到班级</span>
          <select class="select" required v-model="classId" :disabled="busy">
            <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }} · {{ room.studentCount }} 人</option>
          </select>
        </label>
        <label class="field"><span class="field-label">签到主题</span>
          <input class="input" :disabled="busy" v-model="title" placeholder="例如 第 3 周 · 多表查询" maxlength="100" required />
        </label>
        <label class="field"><span class="field-label">签到时长（分钟）</span>
          <input class="input" :disabled="busy" v-model.number="minutes" type="number" min="1" max="180" required />
        </label>
        <label class="field"><span class="field-label">签到码</span>
          <input class="input" :disabled="busy" v-model="code" type="text" inputmode="numeric" autocomplete="off"
                 placeholder="设置 4 至 8 位数字" pattern="[0-9]{4,8}" maxlength="8" required />
        </label>
      </div>
      <div class="toolbar">
        <span class="small muted">立即开始，按发起时的班级名单统计。时长可设为 1 至 180 分钟。</span>
        <span class="spacer"></span>
        <button type="button" class="btn" :disabled="busy" @click="creating = false">取消</button>
        <button class="btn btn-primary" :disabled="busy || !title.trim() || !validCode(code)">立即开始</button>
      </div>
    </form>
    <p v-if="error || loadError" class="login-error" role="alert">{{ error || loadError }}</p>
    <p v-else-if="notice" class="login-notice" role="status">{{ notice }}</p>
    <div class="toolbar filters">
      <select v-if="isTeacher" v-model="filter" class="select" aria-label="筛选班级">
        <option value="">全部班级</option>
        <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
      </select>
      <strong>签到记录 · {{ visible.length }}</strong>
      <span class="spacer"></span><span class="small muted">每 10 秒自动刷新</span>
    </div>
    <div v-if="!visible.length" class="card empty">
      <span v-if="loading">加载中…</span>
      <span v-else-if="isTeacher && !rooms.length">请先创建或关联班级。</span>
      <router-link v-else-if="!isTeacher && !state.user?.classId" to="/student/classes">请先进入「我的班级」加入班级</router-link>
      <span v-else>{{ isTeacher ? '暂无记录，点击「发起签到」开始第一次签到。' : '暂无签到记录，老师发起后会在这里显示。' }}</span>
    </div>
    <article v-for="item in visible" :key="item.id" class="card session" :class="{ active: item.active }">
      <div class="card-pad toolbar session-body">
        <div class="intro">
          <div class="toolbar">
            <strong>{{ item.title }}</strong>
            <span class="tag" :class="item.active ? 'info' : 'muted'">{{ item.active ? '进行中' : '已结束' }}</span>
          </div>
          <p class="small muted">{{ item.className }}</p>
          <div v-if="isTeacher && item.active && item.code" class="toolbar code-line">
            <button class="btn btn-sm" :aria-expanded="revealed === item.id"
                    @click="revealed = revealed === item.id ? '' : item.id">
              {{ revealed === item.id ? '隐藏签到码' : '查看签到码' }}
            </button>
            <strong v-if="revealed === item.id" class="mono">{{ item.code }}</strong>
          </div>
          <div class="small muted">{{ item.startedAt.replace('T', ' ') }} 开始 · {{ item.endsAt.slice(0, 10) === item.startedAt.slice(0, 10) ? item.endsAt.slice(11) : item.endsAt.replace('T', ' ') }} 截止</div>
        </div>
        <template v-if="isTeacher">
          <div class="progress">
            <div class="small">已签到 <b>{{ item.signed }} / {{ item.total }}</b> 人</div>
            <progress :max="item.total" :value="item.signed"></progress>
          </div>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="busy" @click="toggleRoster(item.id)">{{ expanded === item.id ? '收起名单' : '查看名单' }}</button>
            <button class="btn btn-sm" :disabled="busy" @click="act(() => attendanceApi.exportRoster(item))">导出签到表</button>
            <button v-if="item.active" class="btn btn-sm btn-danger" :disabled="busy" @click="close(item)">结束签到</button>
          </div>
        </template>
        <div v-else-if="item.signedAt" class="toolbar">
          <span class="tag ok">已签到</span><span class="small muted">{{ item.signedAt.replace('T', ' ') }}</span>
        </div>
        <form v-else-if="item.active" class="toolbar sign-form" @submit.prevent="sign(item)">
          <input class="input" type="text" inputmode="numeric" autocomplete="off" v-model="answers[item.id]"
                 :aria-label="item.title + '签到码'" placeholder="输入 4 至 8 位签到码" pattern="[0-9]{4,8}"
                 maxlength="8" :disabled="busy" required />
          <button class="btn btn-primary" :disabled="busy || !validCode(answers[item.id])">立即签到</button>
        </form>
        <span v-else class="tag warn">未签到</span>
      </div>
      <div v-if="isTeacher && expanded === item.id" class="roster">
        <div class="toolbar">
          <strong>签到名单</strong>
          <label class="small"><input v-model="missingOnly" type="checkbox" /> 只看未签到（{{ roster.filter(s => !s.signedAt).length }}）</label>
        </div>
        <div v-if="!roster.length && (loading || busy)" class="empty">正在读取名单…</div>
        <div v-else-if="!students.length" class="empty">全部学生已签到</div>
        <div v-else class="table-wrap">
          <table class="table">
            <thead><tr><th>学号</th><th>姓名</th><th>状态</th><th>签到时间</th></tr></thead>
            <tbody><tr v-for="s in students" :key="s.id">
              <td>{{ s.studentNo || '—' }}</td><td>{{ s.name }}</td>
              <td><span class="tag" :class="s.signedAt ? 'ok' : 'warn'">{{ s.signedAt ? '已签到' : '未签到' }}</span></td>
              <td>{{ s.signedAt?.replace('T', ' ') || '—' }}</td>
            </tr></tbody>
          </table>
        </div>
      </div>
    </article>
  </div>
</template>

<style scoped>
@import '../course.css';
.form-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr) 144px 174px; gap: 14px; }
.session { margin-bottom: 12px; }
.session.active { border-left: 4px solid var(--primary); }
.session-body { gap: 14px 24px; }
.intro { flex: 1 1 300px; min-width: 0; }
.intro p { margin: 4px 0 2px; }
.code-line { margin: 6px 0; }
.code-line strong { color: var(--primary); font-size: 20px; letter-spacing: 3px; }
.sign-form { flex-wrap: nowrap; max-width: 100%; }
.sign-form .input { width: 185px; min-width: 0; }
.progress { width: 140px; }
.progress b { color: var(--primary); }
progress { display: block; width: 100%; height: 10px; accent-color: var(--primary); margin-top: 5px; }
.roster { border-top: 1px solid var(--line); }
.roster .toolbar { padding: 12px 18px; }
.table-wrap { max-height: 380px; }
.table th { position: sticky; top: 0; }
@media (max-width: 980px) {
  .form-grid { display: block; }
  .session-body .toolbar { gap: 6px; }
}
</style>
