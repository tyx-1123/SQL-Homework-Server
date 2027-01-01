<script setup lang="ts">
import { stageLabel } from '../../grading'
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { assignmentApi, classApi } from '../../api'
import AssignmentFormCard from '../../components/AssignmentFormCard.vue'
import ResultTable from '../../components/ResultTable.vue'
import StatusTag from '../../components/StatusTag.vue'
import type { Assignment, ClassInfo, QueryResult, Rubric } from '../../types'

const router = useRouter()
const list = ref<Assignment[]>([])
const classes = ref<ClassInfo[]>([])
const showForm = ref(false)
const editing = ref<Assignment | null>(null)
let formVersion = 0
const saving = ref(false)
const uploadingImage = ref(false)
const extractingImage = ref(false)
const message = ref('')
const ocrWarnings = ref<string[]>([])
const expectedColumns = ref<string[]>([])
const expectedRows = ref<string[][]>([])
const resultConfirmed = ref(false)
const previewingSql = ref(false)
const referencePreview = ref<{ sql: string; result: QueryResult } | null>(null)

const extraRooms = ref<string[]>([])
const defaults = { sql_audit: 10, requirement: 30, execution: 20, image_match: 30, quality: 10 }
const legacy = { sql_audit: 10, requirement: 45, execution: 25, image_match: 20, quality: 0 }
const rubric = reactive<Rubric>({ weights: { ...defaults }, fixtures: [], topic: '' })
const weightTotal = computed(() => Object.values(rubric.weights).reduce((a, b) => a + Number(b), 0))
const previewKey = computed(() => JSON.stringify([form.referenceSql.trim(), rubric.fixtures]))
const form = reactive({
  title: '',
  classId: '',
  deadline: '',
  requirement: '',
  referenceImage: '',
  referenceSql: '',
  ignoreRowOrder: false,
  initSql: '',
})

onMounted(async () => {
  const [items, rooms] = await Promise.all([assignmentApi.list(), classApi.list()])
  list.value = items
  classes.value = rooms
})

function openForm(item?: Assignment) {
  showForm.value = true
  message.value = ''
  formVersion++
  editing.value = item ?? null
  extraRooms.value = []
  rubric.weights = { ...(item?.gradingConfig?.weights ?? (item ? legacy : defaults)) }
  rubric.fixtures = [...(item?.gradingConfig?.fixtures ?? [])]
  rubric.topic = item?.gradingConfig?.topic ?? ''
  form.title = item?.title ?? ''
  form.classId = item?.classId ?? classes.value[0]?.id ?? ''
  form.deadline = item?.deadline ?? ''
  form.requirement = item?.requirement ?? ''
  form.referenceImage = item?.referenceImage ?? ''
  form.referenceSql = item?.referenceSql ?? ''
  referencePreview.value = null
  form.ignoreRowOrder = item?.ignoreRowOrder ?? false
  expectedColumns.value = [...(item?.expectedResult?.columns ?? [])]
  expectedRows.value = (item?.expectedResult?.rows ?? []).map((row) => row.map((cell) => cell === null ? 'NULL' : String(cell)))
  resultConfirmed.value = Boolean(item?.expectedResult)
  ocrWarnings.value = []
  form.initSql = item?.initSql ?? ''
}

async function save() {
  if (!form.title.trim()) {
    message.value = '请填写作业标题'
    return
  }
  const original = editing.value
  const version = formVersion
  saving.value = true
  try {
    const columns = expectedColumns.value.map((column) => column.trim())
    const rows = expectedRows.value.map((row) => row.map((cell) => cell.trim()))
    if (columns.length && (columns.some((column) => !column) || rows.some((row) => row.length !== columns.length || row.some((cell) => cell === '')))) {
      message.value = '请检查预期结果：列名和每个单元格都要填写；空值写 NULL'
      return
    }
    if (columns.length && !resultConfirmed.value) {
      message.value = '请核对预期结果表格并勾选确认后保存'
      return
    }
    const sql = form.referenceSql.trim()
    if (weightTotal.value !== 100 || Object.values(rubric.weights).some(w => !Number.isInteger(w) || w < 0)) {
      message.value = '请填写非负整数权重，合计需要 100 分'
      return
    }
    if (rubric.fixtures.length && (!sql || rubric.fixtures.some(seed => !seed.trim()))) {
      message.value = '隐藏测试需要标准查询和完整的初始化脚本'
      return
    }
    const saved = JSON.stringify([original?.referenceSql?.trim(), original?.gradingConfig?.fixtures ?? []])
    if (sql && previewKey.value !== saved && previewKey.value !== referencePreview.value?.sql) {
      message.value = '请先预览当前标准 SQL，确认它能返回预期结果'
      return
    }
    const payload = {
      ...form,
      gradingConfig: rubric,
      expectedResult: columns.length ? { columns, rows } : null,
      status: original?.status ?? 'open',
    }
    if (original) {
      const updated = await assignmentApi.update(original.id, payload)
      const index = list.value.findIndex((item) => item.id === original.id)
      if (index >= 0) list.value[index] = updated
    } else {
      const created = extraRooms.value.length
        ? await assignmentApi.batch(payload, [form.classId, ...extraRooms.value])
        : [await assignmentApi.create(payload)]
      list.value = [...created, ...list.value]
    }
    if (version === formVersion) showForm.value = false
  } catch (e) {
    if (version === formVersion) message.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    saving.value = false
  }
}

async function previewSql() {
  const sql = form.referenceSql.trim()
  const version = formVersion
  const key = previewKey.value
  const isCurrent = () => version === formVersion && key === previewKey.value
  previewingSql.value = true
  message.value = ''
  referencePreview.value = null
  try {
    const result = await assignmentApi.previewReferenceSql(sql, rubric.fixtures)
    if (isCurrent()) referencePreview.value = { sql: key, result }
  } catch (error) {
    if (isCurrent()) message.value = error instanceof Error ? error.message : '标准 SQL 预览失败'
  } finally {
    previewingSql.value = false
  }
}

async function uploadImage(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  const version = formVersion
  uploadingImage.value = true
  message.value = ''
  try {
    const result = await assignmentApi.uploadReferenceImage(file)
    if (version !== formVersion) return
    form.referenceImage = result.url
    expectedColumns.value = []
    expectedRows.value = []
    resultConfirmed.value = false
    ocrWarnings.value = []
    message.value = '参考图已更新，请重新提取并核对预期结果表格'
  } catch (error) {
    if (version === formVersion) message.value = error instanceof Error ? error.message : '图片上传失败'
  } finally {
    uploadingImage.value = false
  }
}

async function extractImage() {
  const version = formVersion
  const image = form.referenceImage
  const isCurrent = () => version === formVersion && image === form.referenceImage
  extractingImage.value = true
  message.value = ''
  try {
    const draft = await assignmentApi.extractReferenceImage(image)
    if (!isCurrent()) return
    expectedColumns.value = draft.columns
    expectedRows.value = draft.rows
    resultConfirmed.value = false
    ocrWarnings.value = draft.warnings
  } catch (error) {
    if (isCurrent()) message.value = error instanceof Error ? error.message : '图片识别失败'
  } finally {
    extractingImage.value = false
  }
}

function addColumn() {
  resultConfirmed.value = false
  expectedColumns.value.push('')
  expectedRows.value.forEach((row) => row.push(''))
}

function removeColumn(index: number) {
  resultConfirmed.value = false
  expectedColumns.value.splice(index, 1)
  expectedRows.value.forEach((row) => row.splice(index, 1))
}

function addRow() {
  resultConfirmed.value = false
  if (!expectedColumns.value.length) addColumn()
  expectedRows.value.push(expectedColumns.value.map(() => ''))
}

function clearExpectedResult() {
  expectedColumns.value = []
  expectedRows.value = []
  ocrWarnings.value = []
  resultConfirmed.value = false
  form.ignoreRowOrder = false
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">作业管理</div>
        <div class="page-sub">发布作业、配置题目要求、标准 SQL 与数据初始化脚本</div>
      </div>
      <button class="btn btn-primary" @click="openForm()">+ 发布新作业</button>
    </div>

    <AssignmentFormCard v-if="showForm" v-model:title="form.title" v-model:class-id="form.classId"
      v-model:extra-rooms="extraRooms" :rooms="classes" :editing="!!editing" :saving="saving" :message="message"
      @cancel="showForm = false" @save="save">
      <div class="field">
        <label class="field-label">截止时间</label>
        <input v-model="form.deadline" class="input" placeholder="2026-12-31 23:59" />
      </div>
      <div class="field">
        <label class="field-label">参考结果图（辅助核对）</label>
        <input v-model="form.referenceImage" class="input" placeholder="本地上传或 HTTPS 图片地址" @change="clearExpectedResult" />
        <input type="file" accept="image/png,image/jpeg,image/webp" :disabled="uploadingImage" style="margin-top: 8px" @change="uploadImage" />
        <div v-if="uploadingImage" class="small muted">图片上传中…</div>
        <img v-if="form.referenceImage" :src="form.referenceImage" alt="参考结果预览" style="max-width: 100%; max-height: 130px; margin-top: 8px; border-radius: 8px" />
        <button v-if="form.referenceImage?.startsWith('/uploads/reference/')" class="btn btn-sm" style="margin-top: 8px" :disabled="extractingImage" @click="extractImage">{{ extractingImage ? '识别中…' : '从图片提取表格草稿' }}</button>
      </div>
      <template #requirements>
        <div class="field">
          <label class="field-label">题目要求</label>
          <textarea v-model="form.requirement" class="textarea" rows="5" placeholder="逐条写清楚要求，判研会逐项核对" />
        </div>
        <div class="field">
          <label class="field-label">数据初始化脚本（可选）</label>
          <textarea v-model="form.initSql" class="textarea" rows="4" placeholder="首次打开作业时填入编辑器，由学生自行运行" />
        </div>
        <div class="field">
          <label class="field-label">教师标准 SQL（推荐）</label>
          <textarea v-model="form.referenceSql" class="textarea" rows="7" placeholder="写完整的 MySQL 脚本，最后一条语句须为返回预期结果的 SELECT" @input="referencePreview = null" />
          <div class="small muted">在独立临时库运行，不会写入学生数据库。判研优先比较标准 SQL 与学生 SQL 的结果，图片仅作展示。</div>
          <button class="btn btn-sm" style="margin-top: 8px" :disabled="previewingSql || !form.referenceSql.trim()" @click="previewSql">{{ previewingSql ? '预览中…' : '运行并预览标准 SQL' }}</button>
          <div v-if="referencePreview?.sql === previewKey" class="table-wrap" style="margin-top: 8px">
            <span v-if="rubric.fixtures.length" class="small muted">已验证 {{ rubric.fixtures.length }} 组，以下显示第一组</span>
            <ResultTable :result="referencePreview.result" />
          </div>
        </div>
      </template>
      <template #grading>
        <details class="card card-pad" style="margin-bottom:14px">
          <summary>评分设置 · 合计 {{ weightTotal }} 分 · {{ rubric.fixtures.length }} 组隐藏测试</summary>
          <div class="toolbar" style="margin:12px 0;flex-wrap:wrap">
            <label v-for="(label, key) in stageLabel" :key="key" class="small">
              {{ label }}
              <input v-model.number="rubric.weights[key]" class="input" type="number" min="0" max="100" style="width:78px" />
            </label>
          </div>
          <input v-model="rubric.topic" class="input" maxlength="60" placeholder="知识点，例如分组聚合或多表连接" />
          <p class="small muted">完整脚本题无需添加用例。查询题可提供最多 5 组隐藏数据，每组包含独立建表和插入脚本。教师标准 SQL 与学生答案均只写一条 SELECT。请在题目中提供表结构说明。</p>
          <div v-for="(_, i) in rubric.fixtures" :key="i" class="field">
            <div class="toolbar">用例 {{ i + 1 }} <button class="btn btn-sm" @click="rubric.fixtures.splice(i, 1)">移除</button></div>
            <textarea v-model="rubric.fixtures[i]" class="textarea" rows="4" placeholder="CREATE TABLE …; INSERT INTO …;" />
          </div>
          <button class="btn btn-sm" :disabled="rubric.fixtures.length >= 5" @click="rubric.fixtures.push('')">添加隐藏测试</button>
        </details>

        <div class="card-pad" style="border: 1px solid var(--line); border-radius: 8px; margin-bottom: 14px">
          <div class="row" style="margin-bottom: 10px"><strong>预期结果表格（自动评分依据）</strong><div class="spacer" /><button class="btn btn-sm" @click="addColumn">加一列</button><button class="btn btn-sm" @click="addRow">加一行</button></div>
          <div class="small muted" style="margin-bottom: 8px">已填写标准 SQL 时优先使用标准 SQL。此表格可用于旧作业或没有标准 SQL 的题目；OCR 只生成草稿，保存前须逐格确认。</div>
          <div v-for="warning in ocrWarnings" :key="warning" class="small" style="color: var(--warn); margin-bottom: 6px">{{ warning }}</div>
          <div class="table-wrap" v-if="expectedColumns.length">
            <table class="table">
              <thead><tr><th v-for="(_column, colIndex) in expectedColumns" :key="colIndex"><div class="row"><input v-model="expectedColumns[colIndex]" class="input" :aria-label="`第 ${colIndex + 1} 列列名`" placeholder="列名" @input="resultConfirmed = false" /><button class="btn btn-sm btn-danger" :aria-label="`删除第 ${colIndex + 1} 列`" @click="removeColumn(colIndex)">×</button></div></th><th>操作</th></tr></thead>
              <tbody><tr v-for="(row, rowIndex) in expectedRows" :key="rowIndex"><td v-for="(_cell, colIndex) in row" :key="colIndex"><input v-model="row[colIndex]" class="input" :aria-label="`第 ${rowIndex + 1} 行第 ${colIndex + 1} 列`" placeholder="值 / NULL" @input="resultConfirmed = false" /></td><td><button class="btn btn-sm btn-danger" @click="expectedRows.splice(rowIndex, 1); resultConfirmed = false">删行</button></td></tr></tbody>
            </table>
          </div>
          <div v-else class="small muted">尚未填写。可以从参考图提取草稿，或手动添加列与行。</div>
          <label class="row small" style="margin-top: 10px"><input v-model="form.ignoreRowOrder" type="checkbox" />题目不要求排序，比较时忽略行顺序</label>
          <label v-if="expectedColumns.length" class="row small" style="margin-top: 10px"><input v-model="resultConfirmed" type="checkbox" />我已逐格核对预期结果，确认用它作为自动评分依据</label>
          <button v-if="expectedColumns.length" class="btn btn-ghost btn-sm" style="margin-top: 8px" @click="clearExpectedResult">清空表格，改用图片辅助判研</button>
        </div>
      </template>
    </AssignmentFormCard>

    <div class="card table-wrap">
      <table class="table">
        <thead>
          <tr>
            <th style="width: 34%">作业</th>
            <th>班级</th>
            <th>截止时间</th>
            <th>状态</th>
            <th>提交 / 通过率</th>
            <th style="width: 180px">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="item in list" :key="item.id">
            <td>
              <div style="font-weight: 600">{{ item.title }}</div>
              <div class="small muted">{{ item.createdAt }}</div>
            </td>
            <td>{{ item.className }}</td>
            <td class="num">{{ item.deadline }}</td>
            <td><StatusTag :status="item.status" /></td>
            <td class="num">{{ item.submissionCount ?? 0 }} / {{ Math.round((item.passRate ?? 0) * 100) }}%</td>
            <td>
              <div class="toolbar">
                <button class="btn btn-sm" @click="openForm(item)">编辑</button>
                <button class="btn btn-sm" @click="router.push('/admin/stats')">统计</button>
              </div>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>
