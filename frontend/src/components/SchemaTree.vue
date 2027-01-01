<script setup lang="ts">
import type { SchemaTable } from '../types'

defineProps<{ tables: SchemaTable[] }>()
</script>

<template>
  <div>
    <div v-for="table in tables" :key="table.name" class="schema-table">
      <div class="schema-name">▦ {{ table.name }}</div>
      <div v-for="col in table.columns" :key="col.name" class="schema-col">
        <span>{{ col.name }}</span>
        <span class="row" style="gap: 6px">
          <span class="muted">{{ col.type }}</span>
          <span v-if="col.key" class="key">{{ col.key }}</span>
        </span>
      </div>
    </div>
    <div v-if="!tables.length" class="empty">暂无表结构</div>
  </div>
</template>
