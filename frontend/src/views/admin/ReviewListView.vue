<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { assignmentApi, gradingApi, submissionApi } from '../../api'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment, Submission } from '../../types'

const router = useRouter()
const list = ref<Submission[]>([])
const assignments = ref<Assignment[]>([])
const statusFilter = ref('')
const assignmentFilter = ref('')
const keyword = ref('')

const page = ref(1)
const total = ref(0)
const size = 20
const pages = computed(() => Math.max(1, Math.ceil(total.value / size)))
const error = ref('')
const loading = ref(false)
let sequence = 0

async function load() {
  const current = ++sequence
  loading.value = true
  error.value = ''
  try {
    const result = await submissionApi.list({
      keyword: keyword.value.trim(), assignmentId: assignmentFilter.value,
      status: statusFilter.value, page: page.value, pageSize: size,
    })
    if (current !== sequence) return
    list.value = result.list
    total.value = result.total
    if (page.value > pages.value) page.value = pages.value
  } catch (e) {
    if (current === sequence) error.value = e instanceof Error ? e.message : '无法读取提交'
  } finally {
    if (current === sequence) loading.value = false
  }
}

async function retry(item: Submission) {
  try {
    await gradingApi.retry(item.id)
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '重试失败'
  }
}

watch([keyword, assignmentFilter, statusFilter], (_, __, cleanup) => {
  sequence++
  const timer = window.setTimeout(() => {
    if (page.value === 1) load()
    else page.value = 1
  }, 250)
  cleanup(() => window.clearTimeout(timer))
})
watch(page, load)
onMounted(load)
onMounted(async () => { assignments.value = await assignmentApi.list() })
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">提交批阅</div>
        <div class="page-sub">每名学生每道作业只显示最后一次提交 · 共 {{ total }} 份 · 第 {{ page }} / {{ pages }} 页</div>
      </div>
      <div class="toolbar">
        <input v-model="keyword" class="input" style="width: 180px" placeholder="搜索姓名 / 学号" />
        <select v-model="assignmentFilter" class="select" style="width: 220px">
          <option value="">全部作业</option>
          <option v-for="item in assignments" :key="item.id" :value="item.id">{{ item.title }} · {{ item.className }}</option>
        </select>
        <select v-model="statusFilter" class="select" style="width: 160px">
          <option value="">全部状态</option>
          <option value="unpublished">待复核发布</option>
          <option value="needs_review">AI 建议复核</option>
          <option value="passed">已通过</option>
          <option value="failed_sql">SQL 错误</option>
          <option value="failed_requirement">不符合题目</option>
          <option value="failed_execution">执行失败</option>
          <option value="failed_image">结果不匹配</option>
          <option value="failed_review">复核未通过</option>
          <option value="queued">排队中</option>
          <option value="grading">判研中</option>
          <option value="error">判研异常</option>
        </select>
      </div>
    </div>

    <div class="toolbar" style="margin-bottom:12px">
      <button class="btn" @click="statusFilter='unpublished'">集中复核</button>
      <button class="btn" @click="statusFilter='error'">异常提交</button>
      <button class="btn" @click="load" :disabled="loading">刷新</button>
      <span v-if="error" class="small" style="color:var(--err)">{{ error }}</span>
      <div class="spacer" />
      <button class="btn" :disabled="page <= 1 || loading" @click="page--">上一页</button>
      <button class="btn" :disabled="page >= pages || loading" @click="page++">下一页</button>
    </div>
    <div class="card table-wrap">
      <div v-if="!list.length" class="empty">没有符合条件的提交</div>
      <table v-else class="table">
        <thead>
          <tr>
            <th>学生</th>
            <th>作业</th>
            <th>提交次数</th>
            <th>最后提交时间</th>
            <th>状态</th>
            <th>最新得分</th>
            <th>教师批注</th>
            <th style="width: 90px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in list" :key="item.id">
            <td>
              <div style="font-weight: 600">{{ item.studentName }}</div>
              <div class="small muted">{{ item.className }} · {{ item.studentNo }}</div>
            </td>
            <td>{{ item.assignmentTitle }}</td>
            <td class="num">{{ item.submissionCount }} 次</td>
            <td class="num">{{ item.submittedAt }}</td>
            <td><StatusTag :status="item.status" /></td>
            <td class="num">{{ item.score ?? '—' }}
              <div v-if="item.score != null" class="small muted">{{ item.published ? '已发布' : '待复核发布' }}</div>
            </td>
            <td class="muted small" style="max-width: 220px">{{ item.teacherComment ?? '—' }}</td>
            <td><button v-if="item.status === 'error' && item.score == null" class="btn btn-sm" @click="retry(item)">重新判研</button>
            <button class="btn btn-sm btn-primary" @click="router.push(`/admin/reviews/${item.id}`)">复核</button></td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
