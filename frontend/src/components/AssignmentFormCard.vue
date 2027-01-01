<script setup lang="ts">
import type { ClassInfo } from '../types'

defineProps<{
  rooms: ClassInfo[]
  editing?: boolean
  project?: boolean
  saving: boolean
  message: string
}>()
const title = defineModel<string>('title', { required: true })
const classId = defineModel<string>('classId', { required: true })
const extraRooms = defineModel<string[]>('extraRooms', { required: true })
const emit = defineEmits<{ cancel: []; save: [] }>()
</script>

<template>
  <section class="card card-pad assignment-form">
    <div class="row form-head">
      <strong>{{ editing ? '编辑作业' : project ? '发布新大作业' : '发布新作业' }}</strong>
      <div class="spacer" />
      <button class="btn btn-ghost btn-sm" :disabled="saving" @click="emit('cancel')">关闭</button>
    </div>

    <div :class="{ 'grid-2': editing }">
      <div>
        <div class="field">
          <label class="field-label" for="assignment-title">作业标题</label>
          <input id="assignment-title" v-model="title" class="input" :disabled="saving"
            :maxlength="project ? 100 : undefined"
            :placeholder="project ? '如：2026 秋 · 数据库综合实践' : '如：实验 5：索引与优化'" />
        </div>
        <div class="field">
          <label class="field-label" for="assignment-class">面向班级</label>
          <select id="assignment-class" v-model="classId" class="select" :disabled="saving || !rooms.length" @change="extraRooms = []">
            <option v-if="!rooms.length" value="">暂无可选班级</option>
            <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
          </select>
          <div v-if="!rooms.length" class="field-hint">
            请先在 <router-link to="/admin/students">学生与班级</router-link> 中新建班级，或联系管理员分配班级。
          </div>
          <details v-if="!editing && rooms.length > 1" class="more-rooms">
            <summary>同时发布到其他班级（已选 {{ extraRooms.length }} 个）</summary>
            <label v-for="room in rooms.filter(c => c.id !== classId)" :key="room.id" class="row">
              <input v-model="extraRooms" type="checkbox" :value="room.id" :disabled="saving" />{{ room.name }}
            </label>
          </details>
        </div>
        <slot />
      </div>
      <div v-if="$slots.requirements"><slot name="requirements" /></div>
    </div>
    <slot name="grading" />
    <div v-if="message" class="small form-error" role="alert">{{ message }}</div>
    <div class="toolbar">
      <div class="spacer" />
      <button class="btn" :disabled="saving" @click="emit('cancel')">取消</button>
      <button class="btn btn-primary" :disabled="saving || !classId" @click="emit('save')">
        {{ saving ? '保存中…' : editing ? '保存' : '发布' }}
      </button>
    </div>
  </section>
</template>

<style scoped>
.assignment-form { margin-bottom: 16px; }
.form-head { margin-bottom: 14px; }
.more-rooms { margin-top: 8px; }
summary { cursor: pointer; }
.field-hint a { color: var(--primary); }
.form-error { color: var(--err); margin-bottom: 10px; }
</style>
