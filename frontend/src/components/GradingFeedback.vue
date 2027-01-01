<script setup lang="ts">
import { computed } from 'vue'
import { stageLabel } from '../grading'
import type { GradingStage } from '../types'

const props = defineProps<{ stages: GradingStage[] }>()
const reports = computed(() => props.stages.map(stage => {
  const score = stage.report.match(/^(\d+\/\d+ 分)(?:，|\n)/)
  const text = stage.report.slice(score?.[0].length ?? 0)
  const numbered = !stage.ok && /^1\. /.test(text)
  return {
    ...stage,
    score: score?.[1],
    text,
    items: numbered ? text.split(/\n(?=\d+\. )/).map(line => line.replace(/^\d+\. /, '')) : [],
    suggestion: !stage.ok && stage.stage === 'quality',
  }
}))
</script>

<template>
  <div v-for="stage in reports" :key="stage.stage" class="report-item"
       :class="stage.ok ? 'ok' : stage.suggestion ? 'suggestion' : 'bad'">
    <div class="report-title">
      <span v-if="!stage.suggestion">{{ stage.ok ? '✅' : '❌' }}</span>
      <span>{{ stageLabel[stage.stage] ?? stage.stage }}</span>
      <span v-if="stage.deducted" class="tag warn">扣 {{ stage.deducted }} 分</span>
      <span v-else-if="stage.suggestion" class="tag warn">建议修改</span>
      <span class="num score">{{ stage.score }}</span>
    </div>
    <div v-if="stage.deducted" class="reason-title">{{ stage.archivedFeedback ? '扣分说明' : '扣分原因与修改建议' }}</div>
    <ol v-if="stage.items.length" class="report-text">
      <li v-for="(item, index) in stage.items" :key="index">{{ item }}</li>
    </ol>
    <div v-else class="report-text">{{ stage.text }}</div>
  </div>
</template>

<style scoped>
.suggestion { border-left: 3px solid var(--warn); }
.reason-title { font-size: 12.5px; font-weight: 600; margin-top: 8px; color: var(--ink-2); }
.score { margin-left: auto; white-space: nowrap; }
.report-text { overflow-wrap: anywhere; line-height: 1.6; }
ol.report-text { margin-bottom: 0; padding-left: 1.6em; }
li + li { margin-top: 6px; }
li::marker { font-weight: 600; }
</style>
