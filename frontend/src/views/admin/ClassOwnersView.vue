<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { classApi, userApi } from '../../api'
import type { ManagedClass, ManagedUser } from '../../types'

const rooms = ref<ManagedClass[]>([])
const teachers = ref<ManagedUser[]>([])
const busy = ref(false)
const error = ref('')
const notice = ref('')

async function refresh() {
  busy.value = true
  error.value = notice.value = ''
  try {
    const [classes, users] = await Promise.all([classApi.management(), userApi.list({ role: 'teacher' })])
    rooms.value = classes
    teachers.value = users.filter(t => t.teacherApproved)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '无法读取班级分配信息'
  } finally {
    busy.value = false
  }
}
onMounted(refresh)

function ownerId(room: ManagedClass) {
  return teachers.value.find(t => t.id === room.teacherId)?.id ?? ''
}

async function assign(room: ManagedClass, event: Event) {
  const select = event.target as HTMLSelectElement
  const teacher = teachers.value.find(t => t.id === select.value)
  select.value = ownerId(room)
  if (!teacher || !window.confirm('确认将“' + room.name + '”交给 ' + teacher.name + '（' + teacher.account + '）负责？原教师将失去该班级的管理权限。')) return
  busy.value = true
  error.value = notice.value = ''
  try {
    await classApi.assign(room.id, teacher.id)
    room.teacherId = teacher.id
    notice.value = room.name + ' 已分配给 ' + teacher.name
  } catch (e) {
    error.value = e instanceof Error ? e.message : '班级分配失败'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">班级分配</div>
        <div class="page-sub">为已有班级指定或更换负责教师。教师账号须先通过审核。</div>
      </div>
      <button class="btn btn-sm" :disabled="busy" @click="refresh">刷新</button>
    </div>
    <p v-if="error" class="login-error" role="alert">{{ error }}</p>
    <p v-if="notice" class="login-notice" role="status">{{ notice }}</p>
    <div class="card table-wrap">
      <table v-if="rooms.length" class="table">
        <thead><tr><th>班级</th><th>学生人数</th><th>负责教师</th></tr></thead>
        <tbody>
          <tr v-for="room in rooms" :key="room.id">
            <td>{{ room.name }}</td>
            <td>{{ room.studentCount }}</td>
            <td>
              <select class="select" :aria-label="room.name + '负责教师'" :value="ownerId(room)"
                      :disabled="busy || !teachers.length" @change="assign(room, $event)">
                <option value="" disabled>{{ teachers.length ? '待分配' : '暂无已审核教师' }}</option>
                <option v-for="t in teachers" :key="t.id" :value="t.id">{{ t.name }} · {{ t.account }}</option>
              </select>
            </td>
          </tr>
        </tbody>
      </table>
      <div v-else-if="!error" class="empty">{{ busy ? '加载中…' : '暂无班级，教师创建班级后可在此调整分配。' }}</div>
    </div>
  </div>
</template>
