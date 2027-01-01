<script setup lang="ts">
import { stageLabel } from '../grading'
import type { GradingRaw } from '../types'
defineProps<{ raw?: GradingRaw | null }>()
</script>
<template>
  <div class="small muted" v-if="raw?.score_breakdown" style="margin:8px 0;line-height:1.8">
    <template v-for="(label, key) in stageLabel" :key="key">
      <span style="margin-right:10px" v-if="raw.score_breakdown[key] != null && raw.score_weights?.[key] !== 0">
        {{ label }} {{ raw.score_breakdown[key] }}<template v-if="raw.score_weights">/{{ raw.score_weights[key] }}</template>
      </span>
    </template>
    <div v-if="raw.tests_total">隐藏测试通过 {{ raw.tests_passed }}/{{ raw.tests_total }} 组</div>
  </div>
</template>
