<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { request } from '../../api/http'

interface Operations {
  executor: boolean
  capacity: number
  projectCapacity: number
  projectQueued: number
  queued: number
  running: number
  calls: number
  callLimit: number
  budget: number
  estimatedCost: number | null
  tokens: Record<string, { input: number; output: number }>
}

const status = ref<Operations>()
const loading = ref(false)
const error = ref('')

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    status.value = await request<Operations>('/stats/operations')
  } catch (e) {
    status.value = undefined
    error.value = e instanceof Error ? e.message : '无法读取运行状态'
  } finally {
    loading.value = false
  }
}
onMounted(refresh)
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">运行状态</div>
        <div class="page-sub">查看判研服务、任务队列和今日模型用量</div>
      </div>
      <button class="btn btn-sm" :disabled="loading" @click="refresh">{{ loading ? '刷新中…' : '刷新' }}</button>
    </div>
    <p v-if="error" class="login-error" role="alert">{{ error }}</p>
    <template v-if="status">
      <div class="kpi-grid">
        <div class="card kpi">
          <div class="kpi-label">MySQL 执行器</div>
          <div class="kpi-value" :style="{ color: status.executor ? 'var(--ok)' : 'var(--err)' }">
            {{ status.executor ? '正常' : '异常' }}
          </div>
        </div>
        <div class="card kpi">
          <div class="kpi-label">处理中</div>
          <div class="kpi-value">{{ status.running }}</div>
        </div>
        <div class="card kpi">
          <div class="kpi-label">排队中</div>
          <div class="kpi-value">{{ status.queued }}</div>
        </div>
        <div class="card kpi">
          <div class="kpi-label">今日模型调用</div>
          <div class="kpi-value">{{ status.calls }} <span class="small muted">/ {{ status.callLimit }} 次</span></div>
        </div>
      </div>
      <section class="card table-wrap">
        <div class="card-pad toolbar">
          <strong>任务队列</strong>
          <span v-if="!status.capacity || !status.projectCapacity || !status.executor" class="tag warn">
            判研服务异常，请检查执行器和后台进程。
          </span>
        </div>
        <table class="table">
          <thead><tr><th>任务类型</th><th>并发上限</th><th>排队数量</th></tr></thead>
          <tbody>
            <tr><td>平时作业</td><td>{{ status.capacity }}</td><td>{{ status.queued - status.projectQueued }}</td></tr>
            <tr><td>大作业</td><td>{{ status.projectCapacity }}</td><td>{{ status.projectQueued }}</td></tr>
          </tbody>
        </table>
      </section>
      <section class="card table-wrap">
        <div class="card-pad toolbar">
          <strong>今日模型用量</strong>
          <span v-if="status.estimatedCost != null" class="small muted">
            预估费用 {{ status.estimatedCost }}{{ status.budget ? ' / 预算 ' + status.budget : '（按配置单价）' }}
          </span>
          <span v-if="status.callLimit > 0 && status.calls >= status.callLimit * 0.8" class="tag warn">
            今日调用额度已用去八成以上，请检查余量。
          </span>
        </div>
        <table v-if="Object.keys(status.tokens).length" class="table">
          <thead><tr><th>模型</th><th>输入 tokens</th><th>输出 tokens</th></tr></thead>
          <tbody>
            <tr v-for="(usage, model) in status.tokens" :key="model">
              <td>{{ model }}</td><td>{{ usage.input.toLocaleString() }}</td><td>{{ usage.output.toLocaleString() }}</td>
            </tr>
          </tbody>
        </table>
        <div v-else class="empty">今日暂无用量明细</div>
      </section>
    </template>
  </div>
</template>

<style scoped>
section { margin-top: 16px; }
th { width: 33.33%; }
</style>
