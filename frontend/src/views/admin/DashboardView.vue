<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { statsApi } from '../../api'
import type { DashboardStats } from '../../types'

const stats = ref<DashboardStats | null>(null)
const loading = ref(false)

async function load() {
  loading.value = true
  try {
    stats.value = await statsApi.dashboard()
  } finally {
    loading.value = false
  }
}

onMounted(load)
</script>

<template>
  <div v-if="stats">
    <div class="page-head">
      <div>
        <div class="page-title">工作台</div>
        <div class="page-sub">待复核、判研异常和得分分布按每人每题最后一次提交统计</div>
      </div>
      <div class="toolbar">
        <button class="btn btn-sm" :disabled="loading" @click="load">{{ loading ? '刷新中…' : '刷新' }}</button>
      </div>
    </div>

    <div class="kpi-grid" style="margin-bottom: 16px">
      <div class="card kpi">
        <div class="kpi-label">待老师查看</div>
        <div class="kpi-value" style="color: var(--warn)">{{ stats.pendingReviews }}</div>
        <div class="kpi-foot">判研完成，等待教师复核发布</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">判研异常</div>
        <div class="kpi-value" style="color: var(--err)">{{ stats.gradingErrors }}</div>
        <div class="kpi-foot">工作流执行失败或超时</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">总体通过率</div>
        <div class="kpi-value">{{ Math.round(stats.passRate * 100) }}%</div>
        <div class="kpi-foot">全部提交中通过的比例</div>
      </div>
      <div class="card kpi">
        <div class="kpi-label">累计提交次数</div>
        <div class="kpi-value">{{ stats.totalSubmissions }}</div>
        <div class="kpi-foot">今日 {{ stats.todaySubmissions }} 次</div>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 1.4fr 1fr; gap: 14px; margin-bottom: 14px">
      <div class="card card-pad">
        <div class="row" style="margin-bottom: 14px">
          <strong>近 7 天提交趋势</strong>
          <div class="spacer" />
          <span class="small muted">提交 / 通过</span>
        </div>
        <div style="display: flex; align-items: flex-end; gap: 18px; height: 180px; padding: 0 6px">
          <div v-for="item in stats.trend" :key="item.date" style="flex: 1; display: flex; flex-direction: column; align-items: center; gap: 6px; height: 100%">
            <div style="flex: 1; display: flex; align-items: flex-end; gap: 4px; width: 100%; justify-content: center">
              <div :style="{ width: '38%', height: item.submitted * 4 + 'px', background: '#c7d2fe', borderRadius: '6px 6px 0 0' }" />
              <div :style="{ width: '38%', height: item.passed * 4 + 'px', background: 'var(--primary)', borderRadius: '6px 6px 0 0' }" />
            </div>
            <span class="small muted">{{ item.date }}</span>
          </div>
        </div>
      </div>

      <div class="card card-pad">
        <strong>得分分布</strong>
        <div style="margin-top: 14px">
          <div v-for="item in stats.scoreDistribution" :key="item.range" style="margin-bottom: 12px">
            <div class="row small" style="margin-bottom: 4px">
              <span>{{ item.range }}</span>
              <div class="spacer" />
              <span class="muted num">{{ item.count }} 份</span>
            </div>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: Math.min(100, item.count) + '%' }" />
            </div>
          </div>
        </div>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 1fr 1fr; gap: 14px">
      <div class="card card-pad">
        <strong>最新提交的错误类型 TOP5</strong>
        <div style="margin-top: 10px">
          <div v-for="(item, index) in stats.topErrors" :key="item.type" class="list-row">
            <span class="tag muted">{{ index + 1 }}</span>
            <span style="flex: 1">{{ item.type }}</span>
            <span class="num muted">{{ item.count }} 次</span>
          </div>
        </div>
      </div>
      <div class="card card-pad">
        <strong>各作业通过率</strong>
        <div style="margin-top: 10px">
          <div v-for="item in stats.assignmentPassRate" :key="item.title" class="list-row">
            <span style="width: 70px">{{ item.title }}</span>
            <div class="bar-track" style="flex: 1">
              <div class="bar-fill" :style="{ width: Math.round(item.passRate * 100) + '%' }" />
            </div>
            <span class="num small">{{ Math.round(item.passRate * 100) }}%</span>
          </div>
        </div>
      </div>
    </div>
  </div>
  <div v-else class="empty">加载中…</div>
</template>
