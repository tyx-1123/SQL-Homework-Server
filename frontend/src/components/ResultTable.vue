<script setup lang="ts">
import type { QueryResult } from '../types'

defineProps<{ result: QueryResult | null }>()
</script>

<template>
  <div v-if="result">
    <div class="toolbar" style="margin-bottom: 8px">
      <span class="small muted">{{ result.rows.length }} 行 · {{ result.columns.length }} 列</span>
      <span v-if="result.truncated" class="small muted">已达到预览行数上限</span>
      <span v-if="result.costMs" class="small muted">耗时 {{ result.costMs }}ms</span>
    </div>
    <table class="result-table">
      <thead>
        <tr>
          <th v-for="(col, index) in result.columns" :key="index">{{ col }}</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="(row, index) in result.rows" :key="index">
          <td v-for="(cell, cellIndex) in row" :key="cellIndex" :class="{ null: cell === null }">
            {{ cell === null ? 'NULL' : cell }}
          </td>
        </tr>
      </tbody>
    </table>
  </div>
  <div v-else class="empty">执行 SQL 后这里会显示结果集</div>
</template>
