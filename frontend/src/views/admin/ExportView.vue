<script setup lang="ts">
import { useExports } from '../../useExports'
import { computed, onMounted, ref, watch } from 'vue'
import { assignmentApi, classApi, exportApi, periodApi, projectApi } from '../../api'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment, ClassInfo, ExportJob, Period, ProjectRow } from '../../types'

const assignments = ref<Assignment[]>([])
const classes = ref<ClassInfo[]>([])
const periods = ref<Period[]>([])
const projects = ref<ProjectRow[]>([])
const projectMode = ref(false)
const originals = ref(true)
const reports = ref(true)
const scope = ref<ExportJob['scope']>('assignment')
const search = ref('')
const loading = ref(false)
const downloading = ref('')
const scopeLabels = { assignment: '按作业', class: '按班级', term: '全部班级', period: '按大作业批次', project: '按学生' }
const contentLabels = { grades: '成绩单', originals: '大作业原件', reports: '评分报告', both: '大作业原件及评分报告' }
const scopes = computed<ExportJob['scope'][]>(() => projectMode.value
  ? ['period', 'class', 'project', 'term'] : ['assignment', 'class', 'term'])
const content = computed<ExportJob['content']>(() => !projectMode.value ? 'grades'
  : originals.value && reports.value ? 'both' : originals.value ? 'originals' : 'reports')
const format = ref<'xlsx' | 'csv' | 'zip'>('xlsx')
const selected = ref<string[]>([])
const jobs = ref<ExportJob[]>([])
const working = ref(false)
const error = ref('')
const downloadError = ref('')

const follow = useExports(message => { error.value = message })
function track(job: ExportJob) {
  follow(job, latest => {
    const i = jobs.value.findIndex(item => item.jobId === latest.jobId)
    if (i >= 0) jobs.value[i] = latest
  })
}

const options = computed(() => {
  switch (scope.value) {
    case 'period': return periods.value.map(p => ({
      id: p.id, label: p.name + ' · ' + p.className, detail: '已交 ' + p.submittedCount + ' / ' + p.studentCount + ' 人',
    }))
    case 'project': return projects.value.map(p => ({
      id: p.id, label: [p.studentNo, p.studentName, p.className].filter(Boolean).join(' · '),
      detail: [p.periodName || '历史提交', p.title, '第 ' + p.submissionCount + ' 次',
        p.published ? '已发布' : p.score != null ? 'AI 暂定' : p.status === 'error' ? '判研异常' : '判研中'].join(' · '),
    }))
    case 'class': return classes.value.map(c => ({ id: c.id, label: c.name, detail: c.studentCount + ' 人' }))
    case 'assignment': return assignments.value.map(a => ({ id: a.id, label: a.title, detail: a.className }))
    default: return []
  }
})
const filtered = computed(() => options.value.filter(item =>
  (item.label + ' ' + item.detail).toLowerCase().includes(search.value.trim().toLowerCase())))
const allChecked = computed(() => filtered.value.length > 0 && filtered.value.every(item => selected.value.includes(item.id)))

function toggleAll() {
  const visible = new Set(filtered.value.map(item => item.id))
  selected.value = allChecked.value ? selected.value.filter(id => !visible.has(id))
    : [...new Set([...selected.value, ...visible])]
}

function switchMode(files: boolean) {
  if (projectMode.value === files) return
  projectMode.value = files
  scope.value = files ? 'period' : 'assignment'
}

async function loadOptions() {
  const current = scope.value
  loading.value = true
  error.value = ''
  try {
    if (current === 'period') periods.value = await periodApi.list()
    if (current === 'project') projects.value = await projectApi.list()
    if (current === 'assignment') assignments.value = await assignmentApi.list()
    if (current === 'class') classes.value = await classApi.list()
    if (current === scope.value) {
      const available = new Set(options.value.map(item => item.id))
      selected.value = selected.value.filter(id => available.has(id))
    }
  } catch (e) {
    if (current === scope.value) error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    if (current === scope.value) loading.value = false
  }
}

watch(scope, () => {
  selected.value = []
  search.value = ''
  loadOptions()
}, { immediate: true })

onMounted(async () => {
  try {
    const history = await exportApi.history()
    const known = new Set(jobs.value.map(job => job.jobId))
    const previous = history.filter(job => !known.has(job.jobId))
    jobs.value.push(...previous)
    previous.forEach(track)
  } catch (e) { downloadError.value = e instanceof Error ? e.message : '读取记录失败' }
})

async function createExport() {
  error.value = ''
  if (projectMode.value && !originals.value && !reports.value) {
    error.value = '请至少选择一种文件'
    return
  }
  if (scope.value !== 'term' && !selected.value.length) {
    error.value = '请至少选择一个导出对象'
    return
  }
  working.value = true
  try {
    const job = await exportApi.create({
      scope: scope.value, ids: selected.value, format: projectMode.value ? 'zip' : format.value, content: content.value,
    })
    jobs.value = [job, ...jobs.value]
    track(job)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建导出任务失败'
  } finally {
    working.value = false
  }
}

async function download(job: ExportJob) {
  downloadError.value = ''
  downloading.value = job.jobId
  try {
    await exportApi.download(job.jobId, contentLabels[job.content] + '-' + job.jobId + '.' + job.format)
  } catch (e) {
    downloadError.value = e instanceof Error ? e.message : '下载失败'
  } finally { downloading.value = '' }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">导出中心</div>
        <div class="page-sub">导出成绩单，或批量下载学生的大作业原件和评分报告</div>
      </div>
    </div>

    <div class="export-grid">
      <div class="card">
        <div class="tabs" aria-label="导出内容">
          <button class="tab" :class="{ active: !projectMode }" :aria-pressed="!projectMode" @click="switchMode(false)">成绩单</button>
          <button class="tab" :class="{ active: projectMode }" :aria-pressed="projectMode" @click="switchMode(true)">大作业与报告</button>
        </div>
        <div class="card-pad">
          <div v-if="projectMode" class="field">
            <span class="field-label">导出文件</span>
            <div class="toolbar">
              <label class="row"><input type="checkbox" v-model="originals" />学生大作业原件</label>
              <label class="row"><input type="checkbox" v-model="reports" />Word 评分报告</label>
              <span class="tag info">ZIP</span>
            </div>
          </div>
          <div class="field">
            <span class="field-label">导出范围</span>
            <div class="toolbar">
              <label v-for="key in scopes" :key="key" class="row">
                <input v-model="scope" type="radio" :value="key" />{{ scopeLabels[key] }}
              </label>
            </div>
          </div>
          <div v-if="scope !== 'term'" class="field">
            <div class="toolbar">
              <input type="search" v-model="search" class="input search" aria-label="筛选导出对象"
                :placeholder="scope === 'project' ? '搜索姓名、学号、班级、批次或题目' : '搜索名称或班级'" />
              <button class="btn btn-sm" :disabled="loading" @click="loadOptions">刷新</button>
            </div>
            <div class="choices">
              <div v-if="loading" class="empty">加载中…</div>
              <div v-else-if="!filtered.length" class="empty">{{ search ? '未找到匹配项' : scope === 'project' ? '暂无学生提交' : '暂无可选项' }}</div>
              <label v-else v-for="item in filtered" :key="item.id" class="row choice">
                <input type="checkbox" v-model="selected" :value="item.id" />
                <span>{{ item.label }}<span class="small muted detail">{{ item.detail }}</span></span>
              </label>
            </div>
            <div class="toolbar">
              <button class="btn btn-sm btn-ghost" :disabled="!filtered.length || loading" @click="toggleAll">{{ allChecked ? '取消全选' : search ? '全选筛选结果' : '全选' }}</button>
              <span class="small muted">已选 {{ selected.length }} 项</span>
              <button v-if="selected.length" class="btn btn-sm btn-ghost" @click="selected = []">清空</button>
            </div>
          </div>
          <div v-if="!projectMode" class="field">
            <span class="field-label">文件格式</span>
            <div class="toolbar">
              <label v-for="option in ['xlsx', 'csv', 'zip']" :key="option" class="row">
                <input v-model="format" type="radio" :value="option" />{{ option.toUpperCase() }}
              </label>
            </div>
          </div>
          <p v-if="error" class="login-error" role="alert">{{ error }}</p>
          <button class="btn btn-primary" :disabled="working || loading" @click="createExport">{{ working ? '提交中…' : '开始导出' }}</button>
        </div>
      </div>
      <aside class="card card-pad help">
        <template v-if="projectMode">
          <strong>压缩包内容</strong>
          <p>按班级和大作业批次分文件夹，每名学生每批次只取最新提交。</p>
          <p v-if="originals"><b>学生原件</b>保留上传时的 Word 文档，判研未完成也可下载。</p>
          <p v-if="reports"><b>评分报告</b>包含分项得分和评语，区分 AI 暂定分与教师发布分。</p>
          <p><b>导出清单.csv</b>列出提交信息、评分状态和文件路径，尚未生成的报告会在清单中注明。</p>
        </template>
        <template v-else>
          <strong>成绩单内容</strong>
          <p>按每名学生每道作业的最新提交统计，成绩汇总只计入已确认分数。</p>
          <p>XLSX 包含最新提交时间、状态、得分、教师批注和判研明细。</p>
          <p>按班级或全部班级导出 XLSX、ZIP 时附综合成绩表，含平时均分、大作业发布分和未交名单。</p>
        </template>
      </aside>
    </div>

    <div class="card table-wrap">
      <div class="card-pad" style="border-bottom: 1px solid var(--line)"><strong>导出记录</strong></div>
      <div v-if="downloadError" class="card-pad" style="color: var(--err)">{{ downloadError }}</div>
      <table class="table">
        <thead>
          <tr>
            <th>导出内容</th>
            <th>维度</th>
            <th>格式</th>
            <th>状态</th>
            <th>进度</th>
            <th>创建时间</th>
            <th style="width: 90px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="job in jobs" :key="job.jobId">
            <td>{{ contentLabels[job.content] }}<div class="mono small muted">{{ job.jobId }}</div></td>
            <td>{{ scopeLabels[job.scope] }}</td>
            <td>{{ job.format.toUpperCase() }}</td>
            <td><StatusTag :status="job.status" :text="job.status === 'error' ? '导出失败' : undefined" /></td>
            <td style="min-width: 120px">
              <div class="bar-track"><div class="bar-fill" :style="{ width: job.progress + '%' }" /></div>
            </td>
            <td class="num small">{{ job.createdAt }}</td>
            <td>
              <button class="btn btn-sm" :disabled="job.status !== 'done' || !!downloading" @click="download(job)">{{ downloading === job.jobId ? '下载中…' : '下载' }}</button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.export-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(260px, 30%); align-items: start; gap: 14px; margin-bottom: 16px; }
.tabs { border-radius: var(--radius) var(--radius) 0 0; }
.tab { font-size: 14px; padding: 13px 14px; }
.toolbar label, .choice { font-size: 13px; cursor: pointer; gap: 6px; }
.search { flex: 1; min-width: 140px; font-size: 13px; }
.choices { max-height: 225px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
.choice { padding: 9px 12px; overflow-wrap: anywhere; }
.choice + .choice { border-top: 1px solid var(--line); }
.choice:hover { background: var(--primary-soft); }
.detail { display: block; }
input { accent-color: var(--primary); }
.help p { color: var(--muted); font-size: 13px; margin-top: 14px; line-height: 1.8; }
.help b { display: block; color: var(--ink-2); }
@media (max-width: 980px) { .export-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
