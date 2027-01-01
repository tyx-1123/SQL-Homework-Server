<script setup lang="ts">
import type { ProjectRubricConfig } from '../types'
defineProps<{ rubric?: ProjectRubricConfig | null }>()
</script>

<template>
  <details v-if="rubric" class="rubric">
    <summary>教师评分标准 · {{ rubric.items.reduce((sum, item) => sum + item.maximum, 0) }} 分</summary>
    <ol>
      <li v-for="item in rubric.items" :key="item.name">
        <strong>{{ item.name }} · {{ item.maximum }} 分</strong>　{{ item.description }}
      </li>
    </ol>
    <p>各项得分直接相加。查询任务诊断分仅供核对。</p>
  </details>
  <details v-else class="rubric">
    <summary>综合实践评分标准 · 85 分</summary>
    <p>四个目标共 14 项，直接相加，不另加难度分。</p>
    <ol>
      <li><strong>数据库分析与设计 · 40 分</strong>　需求分析 10、数据字典 5、概念结构与 E-R 图 10、逻辑结构与表结构 10、索引和约束 5。</li>
      <li><strong>数据分析和处理 · 35 分</strong>　多表查询、分组统计、视图、存储过程、触发器、事务、游标各 5 分。每项只计一次。</li>
      <li><strong>管理与维护 · 5 分</strong>　核对用户与权限分配是否合理。</li>
      <li><strong>报告书规范性 · 5 分</strong>　项目名称、章节顺序、小节编号、清除模板提示、任务配图各 1 分。</li>
    </ol>
    <p>查询任务单独诊断，未满足题意的任务最高 59 分并待复核。存储程序可验证部分查询，完整过程、触发器和权限操作按材料核验。</p>
  </details>
</template>

<style scoped>
.rubric { margin-bottom: 16px; }
summary { cursor: pointer; }
p { margin: 8px 0; }
ol { margin: 8px 0; padding-left: 20px; line-height: 1.9; }
</style>
