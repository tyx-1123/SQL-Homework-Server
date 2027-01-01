<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { classApi } from '../api'
import { useAuth } from '../stores/auth'
import type { ClassOption } from '../types'
import InviteInput from './InviteInput.vue'

const emit = defineEmits<{ joined: [] }>()
const { state, updateUser } = useAuth()
const studentId = state.user?.id
const rooms = ref<ClassOption[]>([])
const selected = ref('')
const code = ref('')
const loading = ref(true)
const joining = ref(false)
const error = ref('')

onMounted(async () => {
  try {
    const options = await classApi.available()
    if (state.user?.id !== studentId) return
    rooms.value = options
    if (options.length === 1) selected.value = options[0].id
  } catch (e) {
    error.value = e instanceof Error ? e.message : '班级加载失败，请刷新重试'
  } finally {
    loading.value = false
  }
})

async function join() {
  if (joining.value || !selected.value || state.user?.id !== studentId) return
  joining.value = true
  error.value = ''
  try {
    const user = await classApi.join(code.value, selected.value)
    if (state.user?.id !== studentId || user.id !== studentId) return
    updateUser(user)
    emit('joined')
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加入班级失败'
  } finally {
    joining.value = false
  }
}
</script>

<template>
  <form class="card card-pad join-card" @submit.prevent="join">
    <h3>加入班级</h3>
    <p v-if="loading" class="page-sub" role="status">正在加载可选班级…</p>
    <template v-else-if="rooms.length">
      <p class="page-sub">请选择任课教师开放的班级，并填写对应的 8 位邀请码。每名学生只能加入一个班级。</p>
      <fieldset :disabled="joining">
        <label class="field">
          <span class="field-label">选择班级</span>
          <select v-model="selected" class="input" required @change="code = ''; error = ''">
            <option disabled value="">请选择班级</option>
            <option v-for="room in rooms" :key="room.id" :value="room.id">{{ room.name }}</option>
          </select>
        </label>
        <InviteInput v-model="code" />
        <button type="submit" class="btn btn-primary" :disabled="!selected">{{ joining ? '加入中…' : '加入班级' }}</button>
      </fieldset>
    </template>
    <p v-else-if="!error" class="page-sub">暂无开放加入的班级。请联系教师生成有效邀请码，然后刷新。</p>
    <p v-if="error" class="login-error" role="alert">{{ error }}</p>
  </form>
</template>

<style scoped>
.join-card { max-width: 480px; padding: 26px; }
.join-card p { margin: 8px 0 16px; line-height: 1.7; }
.join-card fieldset { border: 0; padding: 0; margin: 0; min-width: 0; }
.join-card select { width: 100%; }
</style>
