<script setup lang="ts">
import { useExports } from '../../useExports'
import { computed, onMounted, ref } from 'vue'
import { assignmentApi, exportApi, submissionApi, projectApi } from '../../api'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment, ExportJob, ProjectRow } from '../../types'

const assignments = ref<Assignment[]>([])
const projects = ref<ProjectRow[]>([])
const grades = ref<Record<string, { score: number; passed: boolean }>>({})
const job = ref<ExportJob | null>(null)
const exporting = ref(false)
const downloading = ref('')
const error = ref('')

const follow = useExports(message => { error.value = message })
const valid = computed(() => Object.values(grades.value))
const pendingReview = computed(() => assignments.value.some(item => item.myStatus === 'needs_review'))
const total = computed(() => valid.value.reduce((sum, grade) => sum + grade.score, 0))
const average = computed(() => valid.value.length ? Math.round(total.value / valid.value.length) : 0)
const passed = computed(() => valid.value.filter(grade => grade.passed).length)

onMounted(async () => {
  const [items, results, history, records] = await Promise.all([
    assignmentApi.list(), submissionApi.scores(), exportApi.history(), projectApi.list(),
  ])
  const latest = new Set<string>()
  projects.value = records.filter(row => {
    const key = row.periodId || row.classId || 'legacy'
    if (latest.has(key)) return false
    latest.add(key)
    return true
  })
  assignments.value = items
  grades.value = results
  if (history[0] && !job.value) {
    job.value = history[0]
    follow(history[0], latest => { if (job.value?.jobId === latest.jobId) job.value = latest })
  }
})

async function exportMine() {
  error.value = ''
  exporting.value = true
  try {
    job.value = await exportApi.create({ scope: 'term', ids: [], format: 'xlsx' })
    follow(job.value, latest => { if (job.value?.jobId === latest.jobId) job.value = latest })
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建导出任务失败'
  } finally {
    exporting.value = false
  }
}

async function downloadJob(target: ExportJob) {
  downloading.value = target.jobId
  error.value = ''
  try {
    await exportApi.download(target.jobId, `成绩单-${target.jobId}.${target.format}`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '下载失败'
  } finally {
    downloading.value = ''
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">成绩与导出</div>
        <div class="page-sub">成绩由教师复核后发布。每道作业只统计最新提交的已发布成绩。</div>
      </div>
      <button class="btn btn-primary" :disabled="exporting" @click="exportMine">
        {{ exporting ? '生成中…' : '导出我的成绩单' }}
      </button>
    </div>

    <div class="kpi-grid" style="margin-bottom: 16px">
      <div class="card kpi">
        <div class="kpi-label">平时总分</div>
        <div v-if="pendingReview" class="kpi-value" style="font-size: 18px">待老师查看</div>
        <div v-else class="kpi-value">{{ valid.length ? total : '—' }}</div>
        <div class="kpi-foot">{{ pendingReview && valid.length ? '已发布成绩合计 ' + total + ' 分' : '按已发布成绩累计' }}</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">平时平均分</div>
        <div class="kpi-value">{{ valid.length ? average : '—' }}</div>
        <div class="kpi-foot">满分 100</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">通过作业</div>
        <div class="kpi-value">{{ valid.length ? passed : '—' }}</div>
        <div class="kpi-foot">按最终通过状态统计</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">作业总数</div>
        <div class="kpi-value">{{ assignments.length }}</div>
        <div class="kpi-foot">本学期</div>
      </div>
    </div>

    <section v-if="projects.length" class="card card-pad" style="margin-bottom:16px">
      <strong>大作业成绩</strong>　<span class="small muted">各批次单独计分，只显示最新一次提交的发布结果</span>
      <p v-for="row in projects" :key="row.id">{{ row.periodName || row.title }}　{{ row.published ? row.score + ' / ' + row.maxScore : row.status === 'needs_review' ? '待老师查看' : '尚未发布' }}　·　第 {{ row.submissionCount }} 次提交</p>
    </section>
    <div v-if="error" class="card card-pad" style="margin-bottom: 16px; color: var(--err)">{{ error }}</div>

    <div v-if="job" class="card card-pad" style="margin-bottom: 16px">
      <div class="row">
        <span class="tag info">导出任务</span>
        <span class="mono small">{{ job.jobId }}</span>
        <StatusTag :status="job.status" />
        <span class="small muted">格式 {{ job.format.toUpperCase() }}</span>
        <div class="spacer" />
        <button class="btn btn-sm" :disabled="job.status !== 'done' || downloading === job.jobId" @click="downloadJob(job)">
          {{ downloading === job.jobId ? '下载中…' : '下载' }}
        </button>
      </div>
    </div>

    <div class="card table-wrap">
      <table class="table">
        <thead>
          <tr>
            <th>作业</th>
            <th>班级</th>
            <th>截止时间</th>
            <th>最近提交</th>
            <th>得分</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in assignments" :key="item.id">
            <td style="font-weight: 600">{{ item.title }}</td>
            <td>{{ item.className }}</td>
            <td class="num">{{ item.deadline }}</td>
            <td><StatusTag :status="item.myStatus ?? 'draft'" /></td>
            <td class="num">{{ grades[item.id]?.score ?? '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
