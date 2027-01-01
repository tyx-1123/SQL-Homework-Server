<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { upload } from '../../api/http'
import { classApi, userApi } from '../../api'
import type { ManagedClass, ManagedUser, ManagedUserInput, Role } from '../../types'

const users = ref<ManagedUser[]>([])
const classes = ref<ManagedClass[]>([])
const keyword = ref('')
const roleFilter = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const notice = ref('')
const editingId = ref<string | null>(null)
const showForm = ref(false)
const form = reactive<ManagedUserInput>({ account: '', name: '', role: 'student', studentNo: '', classId: null, password: '' })

onMounted(async () => {
  try {
    classes.value = await classApi.management()
    await load()
  } catch (e) { error.value = message(e) }
})

function message(e: unknown) { return e instanceof Error ? e.message : '操作失败' }

async function load() {
  loading.value = true
  error.value = ''
  try { users.value = await userApi.list({ keyword: keyword.value, role: roleFilter.value }) }
  catch (e) { error.value = message(e) }
  finally { loading.value = false }
}

async function importCsv(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  input.value = ''
  saving.value = true
  error.value = notice.value = ''
  try {
    const data = await upload<{ count: number }>('/users/import', file)
    notice.value = '已导入 ' + data.count + ' 个学生账号'
    await load()
  } catch (e) { error.value = message(e) }
  finally { saving.value = false }
}

function create() {
  editingId.value = null
  Object.assign(form, { account: '', name: '', role: 'student', studentNo: '', classId: classes.value[0]?.id ?? null, password: '' })
  error.value = ''
  showForm.value = true
}

async function edit(user: ManagedUser) {
  error.value = ''
  try {
    const detail = await userApi.detail(user.id)
    editingId.value = detail.id
    Object.assign(form, { account: detail.account, name: detail.name, role: detail.role,
      studentNo: detail.studentNo ?? '', classId: detail.classId, password: '' })
    showForm.value = true
  } catch (e) { error.value = message(e) }
}

async function save() {
  error.value = ''
  notice.value = ''
  if (!form.account.trim() || !form.name.trim()) { error.value = '请填写账号和姓名'; return }
  if (form.role === 'student' && !form.studentNo?.trim()) { error.value = '学生需要填写学号'; return }
  if (!editingId.value && form.password.length < 8) { error.value = '初始密码至少 8 位'; return }
  if (form.password && form.password.length < 8) { error.value = '密码至少 8 位'; return }
  saving.value = true
  try {
    const payload = { ...form, account: form.account.trim(), name: form.name.trim(),
      studentNo: form.role === 'student' ? form.studentNo?.trim() || null : null,
      classId: form.role === 'student' ? form.classId : null }
    if (editingId.value) await userApi.update(editingId.value, payload)
    else await userApi.create(payload)
    notice.value = editingId.value ? '账户已更新' : '账户已创建，可以使用新账号登录'
    showForm.value = false
    await load()
  } catch (e) { error.value = message(e) }
  finally { saving.value = false }
}

async function remove(user: ManagedUser) {
  if (!window.confirm(`确定删除账号“${user.account}”？已有作业、提交或导出记录的账户不能删除。`)) return
  error.value = ''
  notice.value = ''
  try {
    await userApi.remove(user.id)
    notice.value = '账户已删除'
    await load()
  } catch (e) { error.value = message(e) }
}

async function approveTeacher(user: ManagedUser) {
  error.value = ''
  notice.value = ''
  try {
    await userApi.approveTeacher(user.id)
    notice.value = `已批准 ${user.name} 的教师账号`
    await load()
  } catch (e) { error.value = message(e) }
}

function setRole(role: Role) {
  form.role = role
  if (role !== 'student') { form.classId = null; form.studentNo = null }
  else if (!form.classId) form.classId = classes.value[0]?.id ?? null
}
</script>

<template>
  <div>
    <div class="page-head">
      <div><div class="page-title">用户管理</div><div class="page-sub">创建学生和教师账号，维护登录信息</div></div>
      <button class="btn btn-primary" @click="create">＋ 创建账户</button>
    </div>

    <details class="card card-pad" style="margin-bottom:12px">
      <summary>批量导入学生</summary>
      <p class="small muted">UTF-8 CSV，每次最多 200 行，班级名须已存在。初始密码至少 8 位。请妥善保管含密码的文件。</p>
      <code>账号,姓名,学号,班级,初始密码</code>
      <input type="file" accept=".csv" :disabled="saving" @change="importCsv" />
    </details>
    <div class="card card-pad" style="margin-bottom: 14px">
      <div class="toolbar">
        <input v-model="keyword" class="input" style="max-width: 280px" placeholder="搜索账号、姓名或学号" @keyup.enter="load" />
        <select v-model="roleFilter" class="select" style="max-width: 150px" @change="load">
          <option value="">全部角色</option><option value="student">学生</option><option value="teacher">教师</option><option value="admin">平台管理员</option>
        </select>
        <button class="btn" @click="load">查询</button>
        <span class="small muted">共 {{ users.length }} 个账户</span>
      </div>
    </div>

    <div v-if="error" class="small" style="color: var(--err); margin-bottom: 12px">{{ error }}</div>
    <div v-if="notice" class="small" style="color: var(--ok); margin-bottom: 12px">{{ notice }}</div>

    <div class="card table-wrap">
      <table class="table">
        <thead><tr><th>登录账号</th><th>姓名</th><th>角色</th><th>学号</th><th>班级</th><th>创建时间</th><th>操作</th></tr></thead>
        <tbody>
          <tr v-for="user in users" :key="user.id">
            <td class="mono">{{ user.account }}</td><td>{{ user.name }}</td>
            <td><span :class="['tag', user.role === 'student' ? 'ok' : 'info']">{{ user.role === 'admin' ? '平台管理员' : user.role === 'teacher' ? '教师' : '学生' }}</span><span v-if="user.role === 'teacher' && !user.teacherApproved" class="tag muted" style="margin-left: 6px">待审核</span></td>
            <td>{{ user.studentNo || '—' }}</td><td>{{ user.className || '—' }}</td><td>{{ user.createdAt }}</td>
            <td><div class="toolbar"><button v-if="user.role === 'teacher' && !user.teacherApproved" class="btn btn-sm btn-primary" @click="approveTeacher(user)">批准</button><button class="btn btn-sm" @click="edit(user)">编辑</button><button class="btn btn-sm btn-danger" @click="remove(user)">删除</button></div></td>
          </tr>
        </tbody>
      </table>
      <div v-if="!loading && !users.length" class="empty">暂无匹配账户</div>
      <div v-if="loading" class="empty">加载中…</div>
    </div>

    <div v-if="showForm" class="user-modal-backdrop" @click.self="showForm = false">
      <form class="card card-pad user-modal" @submit.prevent="save">
        <div class="page-head"><div class="page-title">{{ editingId ? '编辑账户' : '创建账户' }}</div><button type="button" class="btn btn-ghost" @click="showForm = false">关闭</button></div>
        <div class="grid-2">
          <label class="field"><span class="field-label">登录账号</span><input v-model="form.account" class="input" required minlength="3" maxlength="64" pattern="[A-Za-z0-9_.-]+" autocomplete="off" /></label>
          <label class="field"><span class="field-label">姓名</span><input v-model="form.name" class="input" required maxlength="64" /></label>
        </div>
        <label class="field"><span class="field-label">角色</span><select :value="form.role" class="select" @change="setRole(($event.target as HTMLSelectElement).value as Role)"><option value="student">学生</option><option value="teacher">教师</option><option v-if="editingId && form.role === 'admin'" value="admin">平台管理员</option></select></label>
        <div v-if="form.role === 'student'" class="grid-2">
          <label class="field"><span class="field-label">学号</span><input v-model="form.studentNo" class="input" required maxlength="32" /></label>
          <label class="field"><span class="field-label">班级</span><select v-model="form.classId" class="select"><option :value="null">暂不分班，由学生凭邀请码加入</option><option v-for="room in classes" :key="room.id" :value="room.id">{{ room.name }}</option></select></label>
        </div>
        <label class="field"><span class="field-label">{{ editingId ? '重置密码（留空则不修改）' : '初始密码' }}</span><input v-model="form.password" type="password" class="input" :required="!editingId" minlength="8" maxlength="128" autocomplete="new-password" /><span class="field-hint">至少 8 位；请安全地告知账户本人</span></label>
        <div v-if="error" class="small" style="color: var(--err); margin-bottom: 12px">{{ error }}</div>
        <div class="toolbar"><div class="spacer" /><button type="button" class="btn" @click="showForm = false">取消</button><button type="submit" class="btn btn-primary" :disabled="saving">{{ saving ? '保存中…' : '保存' }}</button></div>
      </form>
    </div>
  </div>
</template>

<style scoped>
.user-modal-backdrop { position: fixed; inset: 0; background: rgba(15,23,42,.48); display: grid; place-items: center; padding: 20px; z-index: 20; }
.user-modal { width: min(100%, 620px); max-height: 90vh; overflow: auto; }
@media (max-width: 650px) { .user-modal .grid-2 { grid-template-columns: 1fr; gap: 0; } }
</style>
