<script setup lang="ts">
import GradingFeedback from '../../components/GradingFeedback.vue'
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { assignmentApi, gradingApi, sandboxApi, submissionApi } from '../../api'
import { useAuth } from '../../stores/auth'
import ScoreBreakdown from '../../components/ScoreBreakdown.vue'
import CodeEditor from '../../components/CodeEditor.vue'
import ResultTable from '../../components/ResultTable.vue'
import SchemaTree from '../../components/SchemaTree.vue'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment, GradingTask, QueryResult, SandboxSession, SchemaTable, Submission } from '../../types'

const route = useRoute()
const router = useRouter()
const ownerId = useAuth().state.user?.id
const assignmentId = String(route.params.id)
const restoreId = typeof route.query.restore === 'string' ? route.query.restore : ''
const draftKey = ownerId ? `sqlhw:draft:${ownerId}:${assignmentId}` : null

const assignment = ref<Assignment | null>(null)
const session = ref<SandboxSession | null>(null)
const tables = ref<SchemaTable[]>([])
const latestSubmission = ref<Submission | null>(null)

const sql = ref('')
const running = ref(false)
const submitting = ref(false)
const polling = ref(false)
const result = ref<QueryResult | null>(null)
const message = ref('')
const gradingError = ref('')
const task = ref<GradingTask | null>(null)
const loadError = ref('')
const sandboxError = ref('')
const draftSaved = ref(false)

const leftTab = ref<'problem' | 'schema'>('problem')
const rightTab = ref<'result' | 'report'>('result')
const editorRef = ref<InstanceType<typeof CodeEditor> | null>(null)

let pollTimer: number | undefined
let saveTimer: number | undefined
let disposed = false
let pending: { sql: string; key: string } | null = null
const score = computed(() => task.value ? task.value.score : latestSubmission.value?.score)
const stages = computed(() => task.value?.stages ?? latestSubmission.value?.stages ?? [])
const hasReference = computed(() => Boolean(
  assignment.value?.hasReferenceSql || assignment.value?.hasExpectedResult || assignment.value?.referenceImage,
))
const status = computed(() =>
  task.value?.submissionStatus ?? latestSubmission.value?.status ?? assignment.value?.myStatus ?? 'draft',
)

function saveDraft() {
  window.clearTimeout(saveTimer)
  if (!draftKey || saveTimer === undefined) return
  saveTimer = undefined
  localStorage.setItem(draftKey, sql.value)
  draftSaved.value = true
}

function updateSql(value: string) {
  sql.value = value
  draftSaved.value = false
  window.clearTimeout(saveTimer)
  saveTimer = window.setTimeout(saveDraft, 350)
}

async function load() {
  try {
    const detail = await assignmentApi.detail(assignmentId)
    if (disposed) return
    assignment.value = detail
    const draft = draftKey ? localStorage.getItem(draftKey) : null
    sql.value = draft ?? detail.initSql ?? '-- 在这里编写 SQL\nSELECT 1;\n'

    if (restoreId) {
      const source = await submissionApi.detail(restoreId)
      if (disposed) return
      if (source.assignmentId === assignmentId && source.studentId === ownerId &&
          window.confirm('用本次提交替换当前草稿？原提交记录会保留。')) updateSql(source.sqlText)
      router.replace({ path: route.path })
    }

    const [sandbox, history] = await Promise.allSettled([
      sandboxApi.createSession(assignmentId),
      submissionApi.list({ assignmentId, pageSize: 1 }),
    ])
    if (disposed) return
    if (sandbox.status === 'fulfilled') {
      session.value = sandbox.value
      tables.value = sandbox.value.schema
    } else {
      sandboxError.value = sandbox.reason instanceof Error ? sandbox.reason.message : '沙箱初始化失败'
    }
    if (history.status === 'fulfilled' && !latestSubmission.value) {
      const last = history.value.list[0]
      assignment.value.submissionCount = history.value.total
      latestSubmission.value = last ?? null
      if (last?.taskId && ['queued', 'grading'].includes(last.status)) {
        if (!submitting.value) trackTask({ taskId: last.taskId, submissionId: last.id, status: 'queued', stages: [] })
      }
    }
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '作业加载失败'
  }
}

onMounted(() => {
  window.addEventListener('pagehide', saveDraft)
  load()
})
onBeforeUnmount(() => {
  disposed = true
  window.clearTimeout(pollTimer)
  window.removeEventListener('pagehide', saveDraft)
  saveDraft()
})

async function formatSql() {
  try {
    await editorRef.value?.formatSql()
  } catch {
    rightTab.value = 'result'
    message.value = '暂时无法格式化，请检查 SQL 语法'
    result.value = null
  }
}

async function run(selectionOnly = false) {
  if (running.value) return
  if (!session.value) {
    message.value = sandboxError.value || '沙箱尚未就绪，请稍后重试'
    return
  }
  rightTab.value = 'result'
  const payload = selectionOnly ? editorRef.value?.getSelection() ?? '' : sql.value
  if (!payload.trim()) {
    result.value = null
    message.value = selectionOnly ? '请先选中要运行的 SQL' : '请输入 SQL 语句'
    return
  }
  const firstLine = selectionOnly ? editorRef.value?.selectedLine() ?? 1 : 1
  running.value = true
  message.value = ''
  try {
    const res = await sandboxApi.execute(session.value.sessionId, payload)
    if (res.errorLine) editorRef.value?.showError(firstLine + res.errorLine - 1)
    if (res.schema) tables.value = res.schema
    result.value = res.ok ? res.result ?? null : null
    message.value = res.message ?? (res.ok ? '执行成功' : '执行失败')
  } catch (e) {
    result.value = null
    message.value = e instanceof Error ? e.message : '执行失败'
  } finally {
    rightTab.value = 'result'
    running.value = false
  }
}

// 上一次请求完成后再安排下一次，避免慢请求重叠或旧报告覆盖新结果。
function trackTask(initial: GradingTask) {
  const deadline = Date.now() + 180_000
  function update(current: GradingTask) {
    task.value = current
    polling.value = current.status === 'queued' || current.status === 'running'
    if (current.status === 'error') gradingError.value = current.error || '判研失败，请联系教师'
    if (!polling.value) rightTab.value = 'report'
  }

  async function poll() {
    try {
      const current = await gradingApi.detail(initial.taskId)
      if (disposed) return
      update(current)
    } catch {
      // 短时网络错误在截止时间内自动重试。
    }
    if (disposed || !polling.value) return
    if (Date.now() >= deadline) {
      polling.value = false
      gradingError.value = '判研超时，请稍后在提交记录中查看结果'
      rightTab.value = 'report'
      return
    }
    pollTimer = window.setTimeout(poll, 2000)
  }
  update(initial)
  if (polling.value) pollTimer = window.setTimeout(poll, 2000)
}

async function submit() {
  if (!assignment.value || submitting.value || polling.value) return
  rightTab.value = 'report'
  if (!sql.value.trim()) {
    gradingError.value = 'SQL 为空，无法提交'
    return
  }
  submitting.value = true
  gradingError.value = ''
  try {
    if (pending?.sql !== sql.value) {
      pending = { sql: sql.value, key: crypto.randomUUID() }
    }
    const submission = await submissionApi.create({ assignmentId, sqlText: pending.sql, requestId: pending.key })
    pending = null
    if (disposed) return
    latestSubmission.value = submission
    assignment.value.submissionCount = submission.submissionCount ?? assignment.value.submissionCount
    if (submission.taskId) {
      trackTask({ taskId: submission.taskId, submissionId: submission.id, status: 'queued', stages: [] })
    }
  } catch (error) {
    gradingError.value = error instanceof Error ? error.message : '提交失败'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div v-if="assignment">
    <div class="page-head">
      <div>
        <div class="row" style="gap: 8px">
          <button class="btn btn-ghost btn-sm" @click="router.push('/student/assignments')">← 返回</button>
          <span class="page-title">{{ assignment.title }}</span>
          <StatusTag :status="status" />
        </div>
        <div class="page-sub">{{ assignment.className }} · 截止 {{ assignment.deadline }}</div>
      </div>
      <div class="toolbar">
        <span class="small muted">沙箱：{{ session?.database ?? (sandboxError ? '不可用' : '初始化中…') }}</span>
        <span v-if="draftSaved" class="small muted">草稿已保存</span>
      </div>
    </div>

    <div class="workspace">
      <!-- 左：题目 / 表结构 -->
      <section class="pane">
        <div class="tabs">
          <button class="tab" :class="{ active: leftTab === 'problem' }" @click="leftTab = 'problem'">题目要求</button>
          <button class="tab" :class="{ active: leftTab === 'schema' }" @click="leftTab = 'schema'">表结构</button>
        </div>
        <div class="pane-body">
          <template v-if="leftTab === 'problem'">
            <div class="small muted" style="margin-bottom: 8px">题目描述</div>
            <div style="white-space: pre-wrap; font-size: 13.5px; line-height: 1.8">{{ assignment.requirement }}</div>

            <div class="small muted" style="margin: 18px 0 8px">预期结果图</div>
            <img v-if="assignment.referenceImage" :src="assignment.referenceImage" style="width: 100%; border-radius: 8px; border: 1px solid var(--line)" />
            <div v-else-if="assignment.hasReferenceSql || assignment.hasExpectedResult" class="small muted">教师已配置预期结果</div>
            <div v-else class="empty" style="border: 1px dashed var(--line); border-radius: 8px; padding: 26px; font-size: 12.5px">
              教师尚未配置预期结果
            </div>
          </template>

          <template v-else>
            <div v-if="sandboxError" class="log" style="color: var(--err); margin-bottom: 12px">{{ sandboxError }}</div>
            <SchemaTree :tables="tables" />
          </template>
        </div>
        <div style="padding: 12px 14px; border-top: 1px solid var(--line)">
          <button class="btn btn-primary" style="width: 100%; justify-content: center" :disabled="submitting || polling || !hasReference" @click="submit">
            {{ submitting ? '提交中…' : polling ? '判研中…' : assignment.submissionCount ? '再次提交判研' : '提交 AI 判研' }}
          </button>
          <div class="small muted" style="margin-top: 8px; text-align: center">
            <template v-if="hasReference">
              本题已提交 {{ assignment.submissionCount ?? 0 }} 次 · 教师只看最后一次
              <div v-if="latestSubmission">最近提交于 {{ latestSubmission.submittedAt }}</div>
            </template>
            <template v-else>等待教师配置预期结果</template>
          </div>
        </div>
      </section>

      <!-- 中：编辑器 -->
      <section class="pane">
        <div class="pane-head">
          <span class="pane-title">SQL 编辑器</span>
          <div class="toolbar">
            <button class="btn btn-sm" :disabled="running" @click="formatSql">格式化</button>
            <button class="btn btn-sm" :disabled="running || !session" @click="run(true)">运行选中</button>
            <button class="btn btn-sm btn-primary" :disabled="running || !session" @click="run(false)">
              {{ running ? '执行中…' : '运行 ▶' }}
            </button>
          </div>
        </div>
        <div class="editor-shell">
          <CodeEditor ref="editorRef" :tables="tables" :model-value="sql" @update:model-value="updateSql" @run="run(false)" />
        </div>
        <div style="padding: 8px 12px; border-top: 1px solid var(--line); color: var(--muted); font-size: 12px">
          Ctrl/Cmd + Enter 运行 · 结果保存在当前账号的独立数据库；重复运行 CREATE TABLE 请使用 IF NOT EXISTS
        </div>
      </section>

      <!-- 右：结果 / 判研报告 -->
      <section class="pane">
        <div class="tabs">
          <button class="tab" :class="{ active: rightTab === 'result' }" @click="rightTab = 'result'">执行结果</button>
          <button class="tab" :class="{ active: rightTab === 'report' }" @click="rightTab = 'report'">AI 判研</button>
        </div>
        <div class="pane-body">
          <template v-if="rightTab === 'result'">
            <div v-if="message" class="log" :style="{ color: result ? 'var(--ok)' : 'var(--err)' }">{{ message }}</div>
            <ResultTable :result="result" />
          </template>

          <template v-else>
            <div v-if="polling" class="log">{{ task?.progress || '等待判研' }}<span v-if="task?.ahead != null"> · 前方 {{ task.ahead }} 份</span></div>
            <div v-if="gradingError" class="log" style="color: var(--err); margin-bottom: 12px">{{ gradingError }}</div>
            <div v-if="status === 'needs_review'" class="empty">判研已完成，教师复核发布后可查看成绩和报告。</div>
            <template v-else-if="typeof score === 'number'">
              <div class="report-item" style="font-weight: 700">教师复核得分 {{ score }} / 100</div>
              <div v-if="latestSubmission?.teacherComment" class="report-item">
                <div class="report-title">教师批注</div>
                <div class="report-text">{{ latestSubmission.teacherComment }}</div>
              </div>
              <ScoreBreakdown :raw="task ? task.outputs : latestSubmission?.aiRaw" />
              <GradingFeedback :stages="stages" />
            </template>
            <div v-else-if="!polling && !gradingError" class="empty">
              {{ status === 'error' ? '判研异常，请联系教师重试。' : '提交作业并经教师复核后，可在这里查看成绩和报告。' }}
            </div>
          </template>
        </div>
      </section>
    </div>
  </div>
  <div v-else-if="loadError" class="empty">{{ loadError }}</div>
  <div v-else class="empty">作业加载中…</div>
</template>
