<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { classApi, periodApi } from '../api'
import AssignmentFormCard from './AssignmentFormCard.vue'
import ProjectRubricEditor from './ProjectRubricEditor.vue'
import { useAuth } from '../stores/auth'
import type { ClassInfo, Period, PeriodStudent } from '../types'

const props = defineProps<{ periods: Period[]; current?: Period; disabled: boolean; catalog: boolean; loading: boolean }>()
const emit = defineEmits<{ select: [id: string]; published: []; refresh: [] }>()
const { isTeacher } = useAuth()
const rooms = ref<ClassInfo[]>([])
const keyword = ref('')
const phase = ref('')
const roomId = ref('')
const phaseText = { open: '进行中', upcoming: '未开始', closed: '已截止' }
const phaseTone = { open: 'ok', upcoming: 'info', closed: 'muted' }
const visible = computed(() => {
  const term = keyword.value.trim().toLowerCase()
  return props.periods.filter(p => (!roomId.value || roomId.value === p.classId)
    && (!phase.value || phase.value === p.phase)
    && (p.name + ' ' + p.className).toLowerCase().includes(term))
})
function formatTime(value: string) {
  return value.replace('T', ' ').slice(0, 16)
}
const creating = defineModel<boolean>('creating', { required: true })
const extraRooms = ref<string[]>([])
const newRules = ref<InstanceType<typeof ProjectRubricEditor>>()
const editRules = ref<InstanceType<typeof ProjectRubricEditor>>()
const dialog = ref<HTMLDialogElement>()
const editing = ref<Period>()
const editError = ref('')
const formError = ref('')
const notice = ref('')
const showRoster = ref(false)
const missingOnly = ref(true)
const roster = ref<PeriodStudent[]>([])
const busy = ref(false)
const message = ref('')
const template = ref<HTMLInputElement>()
const extension = ref('')
const student = ref('')
const missing = computed(() => roster.value.filter(s => !s.count))
function local(days: number) {
  const d = new Date()
  d.setDate(d.getDate() + days)
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0,16)
}
function newPeriod() {
  return { name: '', classId: roomId.value || rooms.value[0]?.id || '', attempts: '2', start: local(0), deadline: local(14) }
}
const form = ref(newPeriod())
watch(creating, open => {
  if (!open) return
  form.value = newPeriod()
  extraRooms.value = []
  formError.value = notice.value = ''
})
watch(() => props.current?.id, () => {
  roster.value = []
  showRoster.value = false
  student.value = message.value = ''
})
async function run(action: () => Promise<void>) {
  busy.value = true
  message.value = ''
  try { await action() }
  catch (e) { message.value = e instanceof Error ? e.message : '操作失败' }
  finally { busy.value = false }
}
onMounted(() => {
  if (isTeacher.value) run(async () => {
    rooms.value = await classApi.list()
    if (!form.value.classId) form.value.classId = rooms.value[0]?.id || ''
  })
})
async function editRubric(period: Period) {
  editing.value = period
  editError.value = ''
  await nextTick()
  dialog.value?.showModal()
}

async function saveRubric() {
  if (busy.value || !editing.value || !editRules.value) return
  busy.value = true
  editError.value = ''
  try {
    const rubric = editRules.value.rules()
    await periodApi.updateRubric(editing.value.id, rubric)
    dialog.value?.close()
    notice.value = '已更新“' + editing.value.name + '”的评分标准，历史提交不变。'
    emit('refresh')
  } catch (e) {
    editError.value = e instanceof Error ? e.message : '保存评分标准失败'
  } finally { busy.value = false }
}

async function create() {
  if (busy.value || props.loading || props.disabled || !newRules.value) return
  const { name, start, deadline } = form.value
  const file = template.value?.files?.[0]
  if (!name.trim()) {
    formError.value = '请填写作业标题'
    return
  }
  if (!start || !deadline || deadline <= start || Date.parse(deadline) <= Date.now()) {
    formError.value = '截止时间应晚于当前时间和开始时间'
    return
  }
  if (file && (!file.name.toLowerCase().endsWith('.docx') || !file.size || file.size > 15 * 1024 * 1024)) {
    formError.value = '请上传不超过 15 MB 的 .docx 模板'
    return
  }
  busy.value = true
  formError.value = ''
  try {
    const rules = newRules.value.rules()
    const fields: Record<string, string | string[]> = { ...form.value, name: name.trim(), extraClassIds: extraRooms.value }
    if (rules) fields.rubric = JSON.stringify(rules)
    await periodApi.create(fields, file)
    keyword.value = phase.value = roomId.value = ''
    notice.value = '已将“' + name.trim() + '”发布到 ' + (1 + extraRooms.value.length) + ' 个班级。'
    emit('published')
  } catch (e) {
    formError.value = e instanceof Error ? e.message : '发布失败'
  } finally {
    busy.value = false
  }
}
function list(id: string) {
  run(async () => {
    roster.value = await periodApi.roster(id)
    showRoster.value = true
  })
}
function extend(id: string) {
  run(async () => {
    await periodApi.extend(id, student.value, extension.value)
    roster.value = await periodApi.roster(id)
    student.value = ''
    message.value = '已延长该同学的提交期限，提交次数不变。'
  })
}
</script>
<template>
  <AssignmentFormCard v-if="isTeacher && creating" v-model:title="form.name" v-model:class-id="form.classId"
    v-model:extra-rooms="extraRooms" :rooms="rooms" project :saving="busy || loading || disabled" :message="formError"
    @cancel="creating = false" @save="create">
    <div class="field">
      <label class="field-label" for="project-start">开始时间</label>
      <input id="project-start" v-model="form.start" class="input" type="datetime-local" :disabled="busy" />
    </div>
    <div class="field">
      <label class="field-label" for="project-deadline">截止时间</label>
      <input id="project-deadline" v-model="form.deadline" class="input" type="datetime-local" :disabled="busy" />
    </div>
    <div class="field">
      <label class="field-label" for="project-attempts">提交上限</label>
      <select id="project-attempts" v-model="form.attempts" class="select" :disabled="busy">
        <option value="2">2 次</option>
        <option value="1">1 次</option>
      </select>
    </div>
    <div class="field">
      <label class="field-label" for="project-template">综合实践报告模板（可选）</label>
      <input id="project-template" ref="template" class="input" type="file" accept=".docx" :disabled="busy" />
      <div class="field-hint">学生自主拟题。可上传一份不超过 15 MB 的 .docx 模板，供所选班级下载。</div>
    </div>
    <template #grading>
      <ProjectRubricEditor ref="newRules" :disabled="busy" />
    </template>
  </AssignmentFormCard>
  <dialog v-if="isTeacher" ref="dialog" class="rubric-dialog" aria-labelledby="edit-rubric-title" @close="editing = undefined" @cancel="busy && $event.preventDefault()">
    <template v-if="editing">
      <strong id="edit-rubric-title">修改评分标准 · {{ editing.name }} · {{ editing.className }}</strong>
      <p class="small muted">保存后仅对本班本批次的新提交生效。已提交的报告和判研重试沿用原规则。</p>
      <ProjectRubricEditor ref="editRules" :initial="editing.rubric" :disabled="busy" />
      <p v-if="editError" class="login-error" role="alert">{{ editError }}</p>
      <div class="toolbar">
        <div class="spacer" />
        <button class="btn" :disabled="busy" @click="dialog?.close()">取消</button>
        <button class="btn btn-primary" :disabled="busy" @click="saveRubric">{{ busy ? '保存中…' : '保存评分标准' }}</button>
      </div>
    </template>
  </dialog>
  <p v-if="notice && catalog" class="login-notice" role="status">{{ notice }}</p>
  <slot />
  <section class="card card-pad periods">
    <div class="toolbar">
      <template v-if="catalog">
        <strong>大作业列表 · {{ visible.length }} 项</strong>
        <input v-model="keyword" class="input period-search" type="search" aria-label="搜索大作业" placeholder="搜索学期、名称或班级" />
        <select v-model="roomId" class="input" aria-label="筛选班级">
          <option value="">全部班级</option>
          <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
        </select>
        <select v-model="phase" class="input" aria-label="筛选状态">
          <option value="">全部状态</option>
          <option v-for="(label, key) in phaseText" :key="key" :value="key">{{ label }}</option>
        </select>
      </template>
      <template v-else>
        <strong>发布批次</strong>
        <select class="input" aria-label="发布批次" :value="current?.id || ''" :disabled="disabled || busy || loading" @change="emit('select', ($event.target as HTMLSelectElement).value)">
          <option value="">{{ isTeacher ? '全部批次' : '全部提交记录' }}</option>
          <option v-for="p in periods" :key="p.id" :value="p.id">{{ p.className }} · {{ p.name }}（{{ phaseText[p.phase] }}）</option>
        </select>
        <button v-if="current?.hasTemplate" class="btn" :disabled="busy" @click="run(() => periodApi.template(current!.id))">下载模板</button>
      </template>
      <div class="spacer" />
      <button v-if="isTeacher && current && !catalog" class="btn" :disabled="busy" @click="showRoster ? showRoster = false : list(current.id)">{{ showRoster ? '收起名单' : '未交名单与补交' }}</button>
    </div>
    <div v-if="current && !catalog" class="toolbar">
      <strong v-if="isTeacher">{{ current.className }} · {{ current.name }}</strong>
      <span class="tag" :class="phaseTone[current.phase]">{{ phaseText[current.phase] }}</span>
      <span class="small">综合实践报告 · {{ current.maxScore }} 分　限交 {{ current.attempts }} 次　{{ formatTime(current.start) }} 至 {{ formatTime(current.deadline) }}</span>
      <span v-if="isTeacher" class="small muted">本班已交 {{ current.submittedCount }} / {{ current.studentCount }} 人</span>
    </div>
    <p v-else-if="!isTeacher" class="small muted">{{ periods.length ? '选择发布批次后可提交。' : '当前没有可选批次，请确认已入班并等待教师发布。' }}</p>
    <div v-if="catalog" class="table-wrap published">
      <div v-if="loading" class="empty" role="status">正在加载已发布的大作业…</div>
      <div v-else-if="!periods.length" class="empty">暂无已发布的大作业，点击「发布新大作业」创建第一项。</div>
      <div v-else-if="!visible.length" class="empty">没有符合筛选条件的大作业</div>
      <table v-else class="table" aria-label="已发布的大作业">
        <thead><tr>
          <th>大作业 / 班级</th><th>状态</th><th>报告要求</th><th>提交时间</th><th>本班提交进度</th><th>操作</th>
        </tr></thead>
        <tbody>
          <tr v-for="p in visible" :key="p.id">
            <td><strong>{{ p.name }}</strong><div class="small muted">{{ p.className }}</div></td>
            <td><span class="tag" :class="phaseTone[p.phase]">{{ phaseText[p.phase] }}</span></td>
            <td>综合实践报告 · {{ p.maxScore }} 分<div class="small muted">限交 {{ p.attempts }} 次</div></td>
            <td><div>开始　{{ formatTime(p.start) }}</div><div>截止　{{ formatTime(p.deadline) }}</div></td>
            <td>
              <div>已交 {{ p.submittedCount }} / {{ p.studentCount }} 人</div>
              <progress v-if="p.studentCount" :value="p.submittedCount" :max="p.studentCount" aria-label="本班提交进度" />
              <div v-else class="small muted">班级暂无学生</div>
            </td>
            <td>
              <div class="toolbar">
                <button class="btn btn-sm btn-primary" :disabled="busy" @click="emit('select', p.id)">查看详情</button>
                <button class="btn btn-sm" :disabled="busy || loading" @click="editRubric(p)">修改评分标准</button>
                <button v-if="p.hasTemplate" class="btn btn-sm" :disabled="busy" @click="run(() => periodApi.template(p.id))">下载模板</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div v-if="current && showRoster && !catalog" class="table-wrap">
      <div class="toolbar"><strong>未交 {{ missing.length }} / {{ roster.length }} 人</strong>
        <label><input type="checkbox" v-model="missingOnly" /> 只看未交</label>
        <button class="btn btn-sm" :disabled="busy" @click="list(current.id)">刷新名单</button>
      </div>
      <table class="table">
        <thead><tr><th>学号</th><th>姓名</th><th>提交次数</th><th>截止时间</th><th>个人延期</th></tr></thead>
        <tbody><tr v-for="s in missingOnly ? missing : roster" :key="s.id">
          <td>{{ s.studentNo }}</td><td>{{ s.name }}</td><td>{{ s.count }}</td><td>{{ s.deadline.replace('T',' ').slice(0,16) }}</td>
          <td><form v-if="student === s.id" class="toolbar" @submit.prevent="extend(current.id)">
            <input class="input" v-model="extension" type="datetime-local" required />
            <button class="btn btn-sm" :disabled="busy">保存延期</button>
          </form><button v-else class="btn btn-sm" :disabled="busy || s.count >= current.attempts" @click="student = s.id; extension = ''">允许补交</button></td>
        </tr></tbody>
      </table>
    </div>
    <p v-if="message" role="status">{{ message }}</p>
  </section>
</template>
<style scoped>
.rubric-dialog { width: min(940px, 95vw); max-height: 90vh; border: 0; border-radius: var(--radius); color: var(--ink); padding: 20px; }
.rubric-dialog::backdrop { background: rgb(15 23 42 / 42%); }
.rubric-dialog > p { margin: 6px 0 16px; }
.periods { margin-bottom:16px; display:grid; gap:14px; min-width:0; grid-template-columns:minmax(0,1fr) }
.periods p { margin:0 }
.periods .toolbar { flex-wrap:wrap }
.periods select { width:auto; max-width:100% }
.period-search { width: min(240px, 100%); }
.published td { white-space: nowrap; padding-block: 16px; }
.published td:first-child { white-space: normal; min-width: 145px; max-width: 320px; }
.published .toolbar { gap: 6px; }
.published progress { display: block; width: 100px; height: 6px; margin-top: 6px; accent-color: var(--primary); }
</style>
