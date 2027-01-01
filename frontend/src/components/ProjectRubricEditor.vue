<script setup lang="ts">
import { computed, ref } from 'vue'
import { periodApi } from '../api'
import type { ProjectRubricConfig } from '../types'
import ProjectRubric from './ProjectRubric.vue'

const props = defineProps<{ initial?: ProjectRubricConfig | null; disabled: boolean }>()
const draft = ref<ProjectRubricConfig | null>(props.initial
  ? { items: props.initial.items.map(item => ({ ...item })) } : null)
const file = ref<File>()
const picker = ref<HTMLInputElement>()
const importing = ref(false)
const percent = ref(false)
const busy = ref(false)
const error = ref('')
const imported = ref('')
const warnings = ref<string[]>([])
const total = computed(() => draft.value?.items.reduce((sum, item) => sum + Number(item.maximum), 0) ?? 85)

async function manual() {
  busy.value = true
  error.value = ''
  try { draft.value = await periodApi.defaultRubric() }
  catch (e) { error.value = e instanceof Error ? e.message : '无法读取默认规则' }
  finally { busy.value = false }
}

function reset() {
  if (!window.confirm('恢复默认的 14 项评分标准？当前编辑的规则将被替换。')) return
  percent.value = false
  draft.value = null
  imported.value = error.value = ''
  warnings.value = []
  closeImport()
}
function closeImport() {
  importing.value = false
  file.value = undefined
  error.value = ''
}
function choose() {
  file.value = picker.value?.files?.[0]
  error.value = ''
}
async function downloadSample() {
  busy.value = true
  error.value = ''
  try {
    const { items } = await periodApi.defaultRubric()
    const rows = items.map(item => [item.name, item.maximum, ''].join(','))
    const url = URL.createObjectURL(new Blob(['\uFEFF评分项,分值,评分细则\r\n' + rows.join('\r\n')], { type: 'text/csv;charset=utf-8' }))
    const link = document.createElement('a')
    link.href = url
    link.download = '大作业评分标准示例.csv'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '无法下载示例'
  } finally { busy.value = false }
}
async function extract() {
  const source = file.value
  if (!source || busy.value) return
  if (source.size > 10 * 1024 * 1024) {
    error.value = '文件超过 10 MB，请精简后重试'
    return
  }
  if (draft.value && !window.confirm('提取成功后将替换当前草稿，是否继续？')) return
  busy.value = true
  error.value = ''
  try {
    const result = await periodApi.extractRubric(source)
    draft.value = { items: result.items }
    imported.value = '已从 ' + source.name + ' 提取 ' + result.items.length + ' 项，请核对分值和细则后再保存。'
    warnings.value = result.warnings
    closeImport()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '提取失败，请核对文件格式'
  } finally { busy.value = false }
}

function rules() {
  if (busy.value) throw new Error('请等待评分标准加载完成')
  if (importing.value) throw new Error('请先提取规则，或取消文件导入')
  if (!draft.value) return null
  const items = draft.value.items.map(item => ({ ...item, name: item.name.trim(), description: item.description.trim() }))
  if (!items.length || items.some(i => !i.name)) throw new Error('请填写评分项名称')
  if (items.some(i => !Number.isInteger(i.maximum) || i.maximum < 1 || i.maximum > 100))
    throw new Error('每个评分项的分值须为 1 至 100 的整数')
  if (new Set(items.map(item => item.name.toLowerCase())).size !== items.length)
    throw new Error('评分项名称不能重复')
  if (percent.value && total.value !== 100) throw new Error('请将各项权重合计调整为 100%')
  return { items }
}
defineExpose({ rules })
</script>

<template>
  <fieldset class="editor" :disabled="busy || disabled">
    <div class="toolbar">
      <strong>评分标准</strong>
      <span class="tag info">{{ draft ? '自定义' : '默认规则' }} · {{ draft?.items.length ?? 14 }} 项</span>
      <strong v-if="percent" :class="total === 100 ? 'total' : 'warning'">权重合计 {{ total }}% / 100%</strong>
      <strong v-else class="total">满分 {{ total }} 分</strong>
      <div class="spacer" />
      <button v-if="!draft && !importing" class="btn btn-sm" type="button" @click="manual">手动分配权重</button>
      <button v-if="!importing" class="btn btn-sm" type="button" @click="importing = true">上传文件提取规则</button>
      <button v-if="draft && !importing" class="btn btn-ghost btn-sm" type="button" @click="reset">恢复默认</button>
    </div>
    <div v-if="importing" class="import-box">
      <div class="toolbar">
        <input ref="picker" type="file" accept=".docx,.pdf,.xlsx,.csv,.txt,.md" aria-label="选择评分标准文件" @change="choose" />
        <button class="btn btn-primary btn-sm" type="button" :disabled="!file" @click="extract">{{ busy ? '提取中…' : '提取规则' }}</button>
        <button class="btn btn-sm" type="button" @click="closeImport">取消导入</button>
        <button class="btn btn-ghost btn-sm" type="button" @click="downloadSample">下载示例 CSV</button>
      </div>
      <p class="field-hint">支持 DOCX、文字版 PDF、XLSX、CSV、TXT 和 Markdown，最大 10 MB。仅提取文字，不保存原文件。</p>
      <p class="field-hint">每行一个评分项，例如“需求分析 20 分，业务流程完整”。表格可用「评分项」「分值」「评分细则」三列。百分比按百分制分值读取。</p>
    </div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <p v-if="imported" class="success" role="status">{{ imported }}</p>
    <p v-for="warning in warnings" :key="warning" class="warning">{{ warning }}</p>
    <ProjectRubric v-if="!draft" class="default-rules" />
    <template v-else>
      <div class="toolbar scale">
        <label><input type="radio" v-model="percent" :value="false" /> 按分值分配</label>
        <label><input type="radio" v-model="percent" :value="true" /> 按百分比分配</label>
      </div>
      <p class="field-hint">{{ percent ? '按百分制计分，每 1% 对应 1 分，各项权重须合计 100%。' : '各项分值相加为满分，权重按分值占比自动计算。' }}评分项和细则对学生可见。</p>
      <div class="rule header"><span>评分项</span><span>评分细则（可选）</span><span>{{ percent ? '权重 (%)' : '分值' }}</span><span>{{ percent ? '分值' : '权重' }}</span></div>
      <div v-for="(item, i) in draft.items" :key="i" class="rule">
        <input v-model="item.name" :aria-label="'评分项 ' + (i + 1)" maxlength="100" class="input" placeholder="评分项名称" />
        <textarea v-model="item.description" :aria-label="'评分细则 ' + (i + 1)" rows="1" maxlength="500" class="input" placeholder="填写评分依据或扣分条件" />
        <input v-model.number="item.maximum" :aria-label="(percent ? '权重 ' : '分值 ') + (i + 1)" type="number" min="1" max="100" step="1" class="input" />
        <span v-if="percent" class="small muted">{{ item.maximum }} 分</span>
        <span v-else class="small muted">{{ total ? (100 * item.maximum / total).toFixed(1) : 0 }}%</span>
        <button class="btn btn-ghost btn-sm" type="button" :aria-label="'移除评分项 ' + (i + 1)" @click="draft.items.splice(i, 1)">移除</button>
      </div>
      <button class="btn btn-sm add" type="button" :disabled="draft.items.length >= 40"
              @click="draft.items.push({ name: '', maximum: 5, description: '' })">+ 添加评分项</button>
    </template>
  </fieldset>
</template>

<style scoped>
.editor { min-width: 0; margin: 0 0 16px; padding: 16px; border: 1px solid var(--line); border-radius: 8px; }
.total { color: var(--primary); }
.scale { margin-top: 12px; font-size: 13px; }
.scale label { cursor: pointer; }
.default-rules { margin: 12px 0 0; color: var(--ink-2); font-size: 13px; }
.import-box { margin-top: 12px; padding: 12px; background: var(--primary-soft); border-radius: 8px; }
p { margin-top: 8px; font-size: 13px; }
.error { color: var(--err); }
.success { color: var(--ok); }
.warning { color: var(--warn); }
.rule { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr) 80px 56px 52px; gap: 10px; align-items: center; margin-top: 8px; }
.header { margin-top: 16px; color: var(--muted); font-size: 12px; }
.rule .input { min-width: 0; padding: 6px 8px; font-size: 13px; }
input[type=file] { max-width: 100%; }
textarea { resize: vertical; line-height: 1.6; }
.add { margin-top: 12px; }
@media (max-width: 760px) {
  .editor { padding: 10px; }
  .header { display: none; }
  .rule { grid-template-columns: 1fr 60px 54px; padding-top: 10px; border-top: 1px solid var(--line); }
  .rule > :nth-child(-n+2) { grid-column: 1 / -1; }
}
</style>
