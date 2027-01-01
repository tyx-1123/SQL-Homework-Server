<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { classApi } from '../../api'
import type { ClassInfo, StudentRow } from '../../types'

const days = ref(7)
const classes = ref<ClassInfo[]>([])
const activeClass = ref<ClassInfo | null>(null)
const students = ref<StudentRow[]>([])
const creating = ref(false)
const name = ref('')
const busy = ref(false)
const loading = ref(true)
const error = ref('')
const notice = ref('')

function fail(e: unknown) {
  error.value = e instanceof Error ? e.message : '操作失败，请重试'
}

async function refresh() {
  loading.value = true
  error.value = notice.value = ''
  try {
    classes.value = await classApi.list()
    const target = classes.value.find(c => c.id === activeClass.value?.id) ?? classes.value[0]
    if (target) await select(target)
    else { activeClass.value = null; students.value = [] }
  } catch (e) { fail(e) }
  finally { loading.value = false }
}
onMounted(refresh)

async function select(item: ClassInfo) {
  activeClass.value = item
  students.value = []
  loading.value = true
  error.value = notice.value = ''
  try {
    students.value = await classApi.students(item.id)
    item.studentCount = students.value.length
  } catch (e) { fail(e) }
  finally { loading.value = false }
}

async function createClass() {
  if (!name.value.trim() || busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try {
    const room = await classApi.create(name.value.trim())
    classes.value.unshift(room)
    creating.value = false
    name.value = ''
    await select(classes.value[0])
  } catch (e) { fail(e) }
  finally { busy.value = false }
}

async function generate(room: ClassInfo) {
  if (busy.value) return
  if (room.inviteCode && !window.confirm('确定重置“' + room.name + '”的邀请码？旧码将立即失效，已入班学生不受影响。')) return
  busy.value = true
  error.value = notice.value = ''
  try {
    await classApi.invite(room, days.value)
    await refresh()
    notice.value = '邀请码已生成，请分享给本班学生。'
  } catch (e) { fail(e) }
  finally { busy.value = false }
}

async function closeInvite(room: ClassInfo) {
  if (!window.confirm('关闭后旧邀请码立即失效，确定关闭？')) return
  busy.value = true
  try {
    await classApi.close(room.id)
    await refresh()
  } catch (e) { fail(e) }
  finally { busy.value = false }
}

async function copyCode(code: string) {
  error.value = notice.value = ''
  try {
    await navigator.clipboard.writeText(code)
    notice.value = '邀请码已复制'
  } catch {
    error.value = '浏览器未允许复制，请选中邀请码手动复制。'
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">学生与班级</div>
        <div class="page-sub">共 {{ classes.length }} 个班级</div>
      </div>
      <div class="toolbar">
        <button class="btn" :disabled="loading || busy" @click="refresh">刷新</button>
        <button class="btn btn-primary" :disabled="loading || busy" @click="creating = true">＋ 新建班级</button>
      </div>
    </div>

    <form v-if="creating" class="card card-pad toolbar create" @submit.prevent="createClass">
      <label for="room-name">班级名称</label>
      <input id="room-name" class="input" v-model="name" maxlength="80" required placeholder="例如 数据库设计 01 班" />
      <button class="btn btn-primary" :disabled="busy || loading || !name.trim()">创建班级</button>
      <button class="btn" type="button" :disabled="busy" @click="creating = false; name = ''; error = ''">取消</button>
    </form>
    <p v-if="error" class="login-error" role="alert">{{ error }}</p>
    <div class="class-grid">
      <div class="card">
        <div class="card-pad" style="border-bottom: 1px solid var(--line)"><strong>班级列表</strong></div>
        <div style="padding: 6px">
          <button
            v-for="item in classes"
            :key="item.id"
            class="list-row room"
            :disabled="busy || loading"
            :aria-pressed="activeClass?.id === item.id"
            @click="select(item)"
          >
            <span style="flex: 1">
              <strong>{{ item.name }}</strong><br />
              <span class="small muted">{{ item.studentCount }} 人 · {{ item.assignmentCount }} 个作业</span>
            </span>
            <span class="tag ok" title="提交通过率">{{ Math.round(item.passRate * 100) }}%</span>
          </button>
          <div v-if="!classes.length && !loading" class="empty">暂无班级</div>
        </div>
      </div>

      <div v-if="activeClass" class="card table-wrap">
        <div class="card-pad">
          <h3>{{ activeClass.name }}</h3>
          <div class="invite">
            <div>
              <strong>班级邀请码</strong>
              <p v-if="activeClass.inviteCode" class="small">{{ activeClass.expiresAt ? '有效期至 ' + activeClass.expiresAt.replace('T',' ').slice(0,16) : '长期有效' }}</p>
              <div class="small muted">全班共用，学生在注册页或登录后的「平时作业」页填写。</div>
            </div>
            <div class="toolbar">
              <template v-if="activeClass.inviteCode">
                <code>{{ activeClass.inviteCode }}</code>
                <button class="btn btn-sm" :disabled="busy || loading" @click="copyCode(activeClass.inviteCode)">复制</button>
                <button class="btn btn-sm" :disabled="busy || loading" @click="closeInvite(activeClass)">关闭邀请码</button>
              </template>
              <select v-model="days" class="input" aria-label="新邀请码有效期">
                <option v-for="d in [1,7,30,0]" :key="d" :value="d">{{ d ? d + ' 天' : '长期有效' }}</option>
              </select>
              <button class="btn btn-sm" :class="{ 'btn-primary': !activeClass.inviteCode }" :disabled="busy || loading" @click="generate(activeClass)">
                {{ activeClass.inviteCode ? '重置邀请码' : '生成邀请码' }}
              </button>
            </div>
          </div>
          <p v-if="notice" class="small success" role="status">{{ notice }}</p>
        </div>
        <table class="table">
          <thead>
            <tr>
              <th>学号</th>
              <th>姓名</th>
              <th>本班累计提交次数</th>
              <th>累计得分</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="student in students" :key="student.id">
              <td class="num">{{ student.studentNo }}</td>
              <td style="font-weight: 600">{{ student.name }}</td>
              <td class="num">{{ student.submissionCount }} 次</td>
              <td class="num">{{ student.totalScore }}</td>
              <td><span class="tag ok">在读</span></td>
            </tr>
          </tbody>
        </table>
        <div v-if="loading" class="empty">正在加载学生名单…</div>
        <div v-else-if="!students.length && !error" class="empty">该班级暂无学生</div>
      </div>
      <div v-else class="card empty">{{ loading ? '正在加载班级…' : '新建班级后即可生成邀请码。' }}</div>
    </div>
  </div>
</template>

<style scoped>
.class-grid { display: grid; grid-template-columns: 275px minmax(0, 1fr); gap: 16px; align-items: start; overflow-wrap: anywhere; }
.create { margin-bottom: 18px; }
.create input { max-width: 320px; }
.room { padding: 12px 10px; border-radius: 8px; cursor: pointer; border: none; background: transparent; text-align: left; width: 100%; }
.room:hover { background: var(--bg); }
.room[aria-pressed=true] { background: var(--primary-soft); color: var(--primary); }
.invite { margin-top: 14px; padding: 15px; display: flex; gap: 12px; align-items: center; flex-wrap: wrap; justify-content: space-between; background: var(--primary-soft); border-radius: 8px; }
.invite code { color: var(--primary); font: 700 21px Consolas, monospace; letter-spacing: .13em; user-select: all; }
.success { color: var(--ok); margin-top: 8px; }
@media (max-width: 1040px) { .class-grid { grid-template-columns: minmax(0, 1fr); } }
</style>
