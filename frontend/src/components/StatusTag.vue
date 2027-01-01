<script setup lang="ts">
import { computed } from 'vue'
import type { SubmissionStatus } from '../types'

const props = defineProps<{ status: SubmissionStatus | string; text?: string }>()

const map: Record<string, { label: string; tone: string }> = {
  draft: { label: '待提交', tone: 'muted' },
  queued: { label: '排队中', tone: 'info' },
  grading: { label: '判研中', tone: 'info' },
  passed: { label: '已通过', tone: 'ok' },
  failed_review: { label: '复核未通过', tone: 'err' },
  failed_sql: { label: 'SQL 错误', tone: 'err' },
  failed_requirement: { label: '不符合题目', tone: 'err' },
  failed_execution: { label: '执行失败', tone: 'err' },
  failed_image: { label: '结果不匹配', tone: 'warn' },
  error: { label: '判研异常', tone: 'err' },
  needs_review: { label: '待老师查看', tone: 'warn' },
  open: { label: '进行中', tone: 'info' },
  closed: { label: '已截止', tone: 'muted' },
  done: { label: '已完成', tone: 'ok' },
  running: { label: '进行中', tone: 'info' },
}

const item = computed(() => map[props.status] ?? { label: props.status, tone: 'muted' })
</script>

<template>
  <span class="tag" :class="item.tone">{{ text ?? item.label }}</span>
</template>
