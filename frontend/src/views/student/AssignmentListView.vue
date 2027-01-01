<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { assignmentApi, authApi } from '../../api'
import { useAuth } from '../../stores/auth'
import JoinClassForm from '../../components/JoinClassForm.vue'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment } from '../../types'

const router = useRouter()
const { state, updateUser } = useAuth()
const studentId = state.user?.id
const error = ref('')
const joined = ref(false)
const list = ref<Assignment[]>([])
const loading = ref(true)
const tab = ref<'todo' | 'done' | 'all'>('todo')
const keyword = ref('')

const filtered = computed(() => {
  let items = list.value
  if (tab.value === 'todo') items = items.filter((item) => !item.submitted && item.status === 'open')
  if (tab.value === 'done') items = items.filter((item) => item.submitted)
  if (keyword.value) items = items.filter((item) => item.title.includes(keyword.value))
  return items
})

async function refresh() {
  loading.value = true
  error.value = ''
  try {
    const current = await authApi.me()
    if (current.id !== studentId || state.user?.id !== studentId) return
    updateUser(current)
    list.value = current.className ? await assignmentApi.list() : []
  } catch (e) {
    error.value = e instanceof Error ? e.message : '作业加载失败'
  } finally {
    loading.value = false
  }
}
onMounted(refresh)

function open(assignment: Assignment) {
  router.push(`/student/assignments/${assignment.id}`)
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">平时作业</div>
        <div v-if="state.user?.className" class="page-sub">
          <span class="tag info">{{ state.user.className }}</span>
          共 {{ list.length }} 个作业，待提交 {{ list.filter((i) => !i.submitted).length }} 个
        </div>
      </div>
      <div class="toolbar">
        <input v-if="state.user?.className" v-model="keyword" class="input" style="width: 220px" placeholder="搜索作业标题" />
        <button class="btn" :disabled="loading" @click="refresh">刷新</button>
      </div>
    </div>

    <div v-if="error" class="login-error" role="alert">{{ error }}</div>
    <JoinClassForm v-if="!state.user?.className && !loading && !error" @joined="joined = true; refresh()" />
    <p v-if="joined && state.user?.className" class="joined" role="status">已加入 {{ state.user.className }}</p>
    <div v-if="state.user?.className || loading" class="card">
      <div class="tabs">
        <button class="tab" :class="{ active: tab === 'todo' }" @click="tab = 'todo'">待提交</button>
        <button class="tab" :class="{ active: tab === 'done' }" @click="tab = 'done'">已提交</button>
        <button class="tab" :class="{ active: tab === 'all' }" @click="tab = 'all'">全部</button>
      </div>

      <div v-if="loading" class="empty">加载中…</div>
      <div v-else-if="!filtered.length" class="empty">暂无作业</div>

      <div v-else class="table-wrap">
        <table class="table">
          <thead>
            <tr>
              <th style="width: 42%">作业</th>
              <th>班级</th>
              <th>截止时间</th>
              <th>状态</th>
              <th>提交次数</th>
              <th style="width: 110px">操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in filtered" :key="item.id">
              <td>
                <div style="font-weight: 600">{{ item.title }}</div>
                <div class="small muted" style="max-width: 520px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap">
                  {{ item.requirement }}
                </div>
              </td>
              <td>{{ item.className }}</td>
              <td class="num">{{ item.deadline }}</td>
              <td>
                <StatusTag :status="item.myStatus ?? (item.submitted ? 'needs_review' : 'draft')" />
                <span v-if="item.status === 'closed'" class="tag muted" style="margin-left: 6px">已截止</span>
              </td>
              <td class="num">{{ item.submissionCount ?? 0 }}</td>
              <td>
                <button class="btn btn-sm btn-primary" @click="open(item)">进入作答</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>

<style scoped>
.joined { color: var(--ok); margin-bottom: 12px; }
.tag { margin-right: 8px; }
</style>
