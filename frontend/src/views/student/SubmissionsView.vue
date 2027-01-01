<script setup lang="ts">
import ScoreBreakdown from '../../components/ScoreBreakdown.vue'
import GradingFeedback from '../../components/GradingFeedback.vue'
import { computed, onMounted, ref } from 'vue'
import { submissionApi } from '../../api'
import StatusTag from '../../components/StatusTag.vue'
import type { Submission } from '../../types'

const list = ref<Submission[]>([])
const expanded = ref<string | null>(null)
const loading = ref(true)

const trend = computed(() => {
  const groups = new Map<string, { title: string; scores: number[] }>()
  for (const item of [...list.value].reverse()) {
    if (!item.published || typeof item.score !== 'number') continue
    const row = groups.get(item.assignmentId) ?? { title: item.assignmentTitle, scores: [] }
    row.scores.push(item.score)
    groups.set(item.assignmentId, row)
  }
  return Array.from(groups.values()).filter(item => item.scores.length > 1)
})

onMounted(async () => {
  list.value = await submissionApi.myList()
  loading.value = false
})
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">提交记录</div>
        <div class="page-sub">教师复核发布后可查看成绩和判研报告。复核前仍可查看和恢复提交的 SQL。</div>
      </div>
    </div>

    <details v-if="trend.length" class="card card-pad" style="margin-bottom:12px">
      <summary>历次已发布成绩</summary>
      <p v-for="row in trend" :key="row.title">{{ row.title }} · {{ row.scores.join(' → ') }}</p>
    </details>
    <div class="card">
      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!list.length" class="empty">还没有提交记录</div>
      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th>作业</th>
              <th>提交时间</th>
              <th>状态</th>
              <th>得分</th>
              <th>教师批注</th>
              <th style="width: 100px">操作</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="item in list" :key="item.id">
              <tr>
                <td style="font-weight: 600">{{ item.assignmentTitle }}</td>
                <td class="num">{{ item.submittedAt }}</td>
                <td><StatusTag :status="item.status" /></td>
                <td class="num">{{ item.published ? item.score : '—' }}</td>
                <td class="muted small">{{ item.teacherComment ?? '—' }}</td>
                <td>
                  <button class="btn btn-sm" @click="expanded = expanded === item.id ? null : item.id">
                    {{ expanded === item.id ? '收起' : item.published ? '查看报告' : '查看提交' }}
                  </button>
                </td>
              </tr>
              <tr v-if="expanded === item.id">
                <td colspan="6" style="background: #fbfcff">
                  <div class="grid-2" style="align-items: start">
                    <div>
                      <div class="small muted" style="margin-bottom: 6px">提交的 SQL</div>
                      <router-link class="btn btn-sm" :to="{path: '/student/assignments/' + item.assignmentId, query: { restore: item.id }}">在编辑器恢复此版本</router-link>
                      <pre class="log" style="background: #0f172a; color: #e2e8f0; padding: 12px; border-radius: 8px; overflow: auto">{{ item.sqlText }}</pre>
                    </div>
                    <div v-if="item.published">
                      <div class="small muted" style="margin-bottom: 6px">判研结论</div>
                      <ScoreBreakdown :raw="item.aiRaw" />
                      <div v-if="item.aiRaw?.image_verdict === 'unknown'" class="small" style="color: var(--warn); margin-bottom: 8px">参考结果暂时无法判断，等待教师核对。</div>
                      <GradingFeedback :stages="item.stages" />
                    </div>
                    <div v-else class="small muted">教师复核发布后可查看成绩和判研报告。</div>
                  </div>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
