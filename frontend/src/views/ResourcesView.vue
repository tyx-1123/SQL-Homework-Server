<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { classApi, resourceApi } from '../api'
import { useAuth } from '../stores/auth'
import type { ClassInfo, TeachingResource } from '../types'

const { isTeacher, state } = useAuth()
const rooms = ref<ClassInfo[]>([])
const items = ref<TeachingResource[]>([])
const filter = ref('')
const search = ref('')
const classId = ref('')
const description = ref('')
const file = ref<File>()
const composing = ref(false)
const loading = ref(false)
const working = ref('')
const error = ref('')
const notice = ref('')
const accept = '.doc,.docx,.xls,.xlsx,.ppt,.pptx,.pdf,.txt,.md,.sql,.csv,.png,.jpg,.jpeg,.webp,.zip,.rar,.7z'
const visible = computed(() => items.value.filter(item =>
  (!filter.value || item.classId === filter.value) &&
  [item.filename, item.description, item.className].join(' ').toLowerCase().includes(search.value.trim().toLowerCase())))

function size(bytes: number) {
  if (bytes < 1024) return bytes + ' B'
  if (bytes < 1048576) return (bytes / 1024).toFixed(1) + ' KB'
  return (bytes / 1048576).toFixed(1) + ' MB'
}

async function refresh() {
  loading.value = true
  error.value = notice.value = ''
  try {
    const [resources, classes] = await Promise.all([resourceApi.list(), isTeacher.value ? classApi.list() : []])
    items.value = resources
    rooms.value = classes
  } catch (e) {
    error.value = e instanceof Error ? e.message : '教学资源加载失败'
  } finally { loading.value = false }
}
onMounted(refresh)

function openForm() {
  classId.value = filter.value || rooms.value[0]?.id || ''
  description.value = error.value = notice.value = ''
  file.value = undefined
  composing.value = true
}

function choose(event: Event) {
  const input = event.target as HTMLInputElement
  const selected = input.files?.[0]
  error.value = ''
  file.value = undefined
  if (!selected) return
  if (!selected.size) error.value = '不能上传空文件'
  else if (selected.size > 15 * 1024 * 1024) error.value = '单个教学资源不能超过 15 MB'
  else if (!accept.split(',').some(ext => selected.name.toLowerCase().endsWith(ext))) error.value = '不支持该文件格式'
  if (error.value) input.value = ''
  else file.value = selected
}

async function upload() {
  if (!file.value || working.value) return
  working.value = 'upload'
  error.value = notice.value = ''
  try {
    const saved = await resourceApi.upload(file.value, classId.value, description.value.trim())
    items.value.unshift(saved)
    filter.value = saved.classId
    search.value = ''
    file.value = undefined
    composing.value = false
    notice.value = '已上传至「' + saved.className + '」，本班学生可下载。'
  } catch (e) {
    error.value = e instanceof Error ? e.message : '上传失败'
  } finally { working.value = '' }
}

async function handle(item: TeachingResource, remove = false) {
  if (working.value) return
  if (remove && !window.confirm('确定删除「' + item.className + '」的资源「' + item.filename + '」？删除后不能恢复。')) return
  working.value = item.id
  error.value = notice.value = ''
  try {
    if (remove) {
      await resourceApi.remove(item.id)
      items.value = items.value.filter(row => row.id !== item.id)
      notice.value = '资源已删除。'
    } else await resourceApi.download(item)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '操作失败'
  } finally { working.value = '' }
}
</script>

<template>
  <div class="course-page">
    <header class="page-head">
      <div>
        <h1 class="page-title">教学资源</h1>
        <p class="page-sub">{{ isTeacher ? '按班级分享课件、实验脚本和学习资料。' : '查看和下载任课教师分享给本班的资料。' }}</p>
      </div>
      <div class="toolbar">
        <button class="btn" :disabled="loading || !!working" @click="refresh">刷新</button>
        <button v-if="isTeacher" class="btn btn-primary" :disabled="composing || !!working || !rooms.length" @click="openForm">上传资源</button>
      </div>
    </header>
    <form v-if="composing" class="card card-pad compose" @submit.prevent="upload">
      <fieldset :disabled="!!working">
        <div class="form-grid">
          <label class="field"><span class="field-label">接收班级</span>
            <select class="select" required v-model="classId">
              <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
            </select>
          </label>
          <label class="field"><span class="field-label">资源说明（选填）</span>
            <input class="input" v-model="description" maxlength="500" placeholder="例如 第 3 周实验，运行前先导入样例数据" />
          </label>
        </div>
        <label class="picker">
          <input type="file" :accept="accept" required @change="choose" />
          <span v-if="file" class="small">{{ size(file.size) }}</span>
          <span class="small muted">支持 Office 文档、PDF、SQL、CSV、TXT、Markdown、常见图片及 ZIP、RAR、7Z。单个文件最大 15 MB。</span>
        </label>
        <div class="toolbar">
          <span class="spacer"></span>
          <button type="button" class="btn" @click="composing = false; file = undefined; error = ''">取消</button>
          <button class="btn btn-primary" :disabled="!file">{{ working === 'upload' ? '上传中…' : '确认上传' }}</button>
        </div>
      </fieldset>
    </form>
    <p v-if="error" class="login-error" role="alert">{{ error }}</p>
    <p v-else-if="notice" class="login-notice" role="status">{{ notice }}</p>
    <div class="toolbar filters">
      <select v-if="isTeacher" class="select" v-model="filter" aria-label="筛选班级">
        <option value="">全部班级</option>
        <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
      </select>
      <input type="search" class="input" v-model="search" placeholder="搜索文件名或资源说明" aria-label="搜索教学资源" />
      <span class="spacer"></span><span class="muted small">共 {{ visible.length }} 个文件</span>
    </div>
    <section class="card">
      <div v-if="!visible.length" class="empty">
        <span v-if="loading">加载中…</span>
        <span v-else-if="isTeacher && !rooms.length">请先创建或关联班级。</span>
        <router-link v-else-if="!isTeacher && !state.user?.classId" to="/student/classes">请先进入「我的班级」加入班级</router-link>
        <span v-else-if="search">没有匹配的资源，请更换关键词。</span>
        <span v-else>{{ isTeacher ? '暂无教学资源，点击「上传资源」分享第一份资料。' : '老师暂未上传教学资源。' }}</span>
      </div>
      <article v-for="item in visible" :key="item.id" class="resource card-pad">
        <span class="extension">{{ item.filename.split('.').pop()?.toUpperCase() }}</span>
        <div class="summary">
          <strong>{{ item.filename }}</strong>
          <p v-if="item.description">{{ item.description }}</p>
          <div class="small muted">{{ item.className }} · {{ size(item.size) }} · {{ item.createdAt }}</div>
        </div>
        <div class="toolbar">
          <button class="btn btn-sm" :disabled="!!working" @click="handle(item)">{{ working === item.id ? '处理中…' : '下载' }}</button>
          <button v-if="isTeacher" class="btn btn-sm btn-danger" :disabled="!!working" @click="handle(item, true)">删除</button>
        </div>
      </article>
    </section>
  </div>
</template>

<style scoped>
@import '../course.css';
fieldset { padding: 0; border: 0; margin: 0; min-width: 0; }
.form-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: 14px; }
.picker { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; border: 1px dashed #bcc4ee; background: #f8faff; border-radius: 8px; padding: 16px; margin-bottom: 14px; }
.picker input { max-width: 100%; color: var(--ink-2); font-size: 13px; }
.picker input::file-selector-button { cursor: pointer; background: var(--primary-soft); color: var(--primary); padding: 6px 12px; border: 0; border-radius: 6px; margin-right: 10px; }
.resource { display: flex; align-items: center; gap: 14px; }
.resource + .resource { border-top: 1px solid var(--line); }
.summary { flex: 1; min-width: 0; }
.summary p { color: var(--ink-2); font-size: 13px; margin: 3px 0; }
.extension { display: grid; place-items: center; width: 48px; height: 48px; background: var(--primary-soft); color: var(--primary); border-radius: 10px; font-size: 12px; font-weight: 700; }
@media (max-width: 760px) {
  .form-grid { display: block; }
  .resource { flex-wrap: wrap; gap: 10px; }
  .resource .toolbar { justify-content: flex-end; width: 100%; }
}
</style>
