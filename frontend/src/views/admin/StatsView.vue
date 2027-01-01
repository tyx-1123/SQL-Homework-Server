<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { request } from '../../api/http'
import { statsApi } from '../../api'
import type { DashboardStats } from '../../types'

type Topic = { room: string; topic: string; count: number; average: number; passed: number }
const topics = ref<Topic[]>([])
const stats = ref<DashboardStats | null>(null)

onMounted(async () => {
  const [overview, grades] = await Promise.all([
    statsApi.dashboard(), request<Topic[]>('/stats/topics'),
  ])
  stats.value = overview
  topics.value = grades
})

const maxCount = (list: { count: number }[]) => Math.max(...list.map((item) => item.count), 1)
</script>

<template>
  <div v-if="stats">
    <div class="page-head">
      <div>
        <div class="page-title">统计报表</div>
        <div class="page-sub">判研数据沉淀为教学反馈，支持按班级与作业维度查看</div>
      </div>
      <div class="toolbar">
        <span class="small muted">数据实时来自提交与判研记录</span>
      </div>
    </div>

    <div class="card table-wrap" style="margin-bottom:14px">
      <div class="card-pad"><strong>班级知识点统计</strong> · 每人每题取最新提交的已确认分</div>
      <table class="table">
        <thead><tr><th>班级</th><th>知识点 / 作业</th><th>已评分人次</th><th>平均分</th><th>通过率</th></tr></thead>
        <tbody><tr v-for="row in topics" :key="row.room + row.topic">
          <td>{{ row.room }}</td><td>{{ row.topic }}</td><td>{{ row.count }}</td><td>{{ row.average }}</td>
          <td>{{ Math.round(row.passed * 100 / row.count) }}%</td>
        </tr></tbody>
      </table>
    </div>
    <div class="grid-2" style="margin-bottom: 14px">
      <div class="card card-pad">
        <strong>最新提交的得分分布</strong>
        <div style="display: flex; align-items: flex-end; gap: 20px; height: 220px; margin-top: 18px; padding: 0 8px">
          <div v-for="item in stats.scoreDistribution" :key="item.range" style="flex: 1; display: flex; flex-direction: column; align-items: center; gap: 8px; height: 100%">
            <div style="flex: 1; display: flex; align-items: flex-end; width: 100%; justify-content: center">
              <div
                :style="{
                  width: '54%',
                  height: (item.count / maxCount(stats.scoreDistribution) * 100) + '%',
                  background: 'linear-gradient(180deg, #818cf8, #4f46e5)',
                  borderRadius: '8px 8px 0 0',
                }"
              />
            </div>
            <div class="small muted">{{ item.range }}</div>
            <div class="small num" style="font-weight: 600">{{ item.count }}</div>
          </div>
        </div>
      </div>

      <div class="card card-pad">
        <strong>各作业通过率</strong>
        <div style="margin-top: 16px">
          <div v-for="item in stats.assignmentPassRate" :key="item.title" style="margin-bottom: 16px">
            <div class="row small" style="margin-bottom: 5px">
              <span>{{ item.title }}</span>
              <div class="spacer" />
              <span class="num">{{ Math.round(item.passRate * 100) }}%</span>
            </div>
            <div class="bar-track"><div class="bar-fill" :style="{ width: Math.round(item.passRate * 100) + '%' }" /></div>
          </div>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card card-pad">
        <strong>最新提交的错误类型 TOP5</strong>
        <div style="margin-top: 12px">
          <div v-for="(item, index) in stats.topErrors" :key="item.type" style="margin-bottom: 14px">
            <div class="row small" style="margin-bottom: 5px">
              <span class="tag muted">{{ index + 1 }}</span>
              <span style="flex: 1">{{ item.type }}</span>
              <span class="num muted">{{ item.count }}</span>
            </div>
            <div class="bar-track">
              <div class="bar-fill" :style="{ width: Math.round((item.count / maxCount(stats.topErrors)) * 100) + '%' }" />
            </div>
          </div>
        </div>
      </div>

      <div class="card card-pad">
        <strong>近 7 天提交 / 通过</strong>
        <div class="table-wrap" style="margin-top: 10px">
          <table class="table">
            <thead>
              <tr><th>日期</th><th>提交</th><th>通过</th><th>通过率</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in stats.trend" :key="item.date">
                <td>{{ item.date }}</td>
                <td class="num">{{ item.submitted }}</td>
                <td class="num">{{ item.passed }}</td>
                <td class="num">{{ item.submitted ? Math.round((item.passed / item.submitted) * 100) : 0 }}%</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </div>
  </div>
  <div v-else class="empty">加载中…</div>
</template>
