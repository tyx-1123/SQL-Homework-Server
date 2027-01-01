<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { settingsApi } from '../../api'
import type { SystemSettings } from '../../types'

const form = reactive<SystemSettings>({
  passScore: 60,
  maxSubmissionsPerDay: 5,
  sandboxTimeoutMs: 5000,
  sandboxRowLimit: 100,
  modelName: '',
})

const saving = ref(false)
const saved = ref(false)
const error = ref('')

onMounted(async () => {
  try {
    Object.assign(form, await settingsApi.get())
  } catch (e) {
    error.value = e instanceof Error ? e.message : '设置加载失败'
  }
})

async function save() {
  saving.value = true
  saved.value = false
  error.value = ''
  try {
    const result = await settingsApi.update({ ...form })
    Object.assign(form, result)
    saved.value = true
  } catch (e) {
    error.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div>
    <div class="page-head">
      <div>
        <div class="page-title">系统设置</div>
        <div class="page-sub">判研阈值、沙箱配额与模型配置</div>
      </div>
    </div>

    <div class="grid-2" style="align-items: start">
      <div class="card card-pad">
        <strong>判研与沙箱</strong>

        <div class="field" style="margin-top: 14px">
          <label class="field-label">及格分数线</label>
          <input v-model.number="form.passScore" type="number" class="input" min="60" max="100" />
          <div class="field-hint">最低为 60 分；题目要求未满足时得分始终低于 60 分</div>
        </div>
        <div class="field">
          <label class="field-label">每人每天最大提交次数</label>
          <input v-model.number="form.maxSubmissionsPerDay" type="number" class="input" min="1" />
        </div>
        <div class="field">
          <label class="field-label">编辑器执行超时（毫秒）</label>
          <input v-model.number="form.sandboxTimeoutMs" type="number" class="input" min="500" step="500" />
        </div>
        <div class="field">
          <label class="field-label">编辑器预览行数（10 至 1000，正式评分最多 100 行）</label>
          <input v-model.number="form.sandboxRowLimit" type="number" class="input" min="10" />
        </div>

        <strong style="display: block; margin-top: 20px">模型</strong>
        <div class="field" style="margin-top: 12px">
          <label class="field-label">判研模型</label>
          <input v-model="form.modelName" class="input" placeholder="与服务端 LLM_MODEL 一致" />
          <div class="field-hint">仅用于展示与记录，实际调用以服务端环境变量为准</div>
        </div>

        <div v-if="error" class="small" style="color: var(--err); margin-top: 10px">{{ error }}</div>
        <div class="toolbar">
          <span v-if="saved" class="small" style="color: var(--ok)">已保存</span>
          <div class="spacer" />
          <button class="btn btn-primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存设置' }}</button>
        </div>
      </div>

      <div class="col">
        <div class="card card-pad">
          <strong>部署与安全</strong>
          <div class="small muted" style="margin: 8px 0 12px; line-height: 2">
            LLM API Key、执行器 Token、MySQL 账号只允许配置在服务端环境变量中；浏览器只访问业务后端的 /api/v1。
          </div>
          <div class="log" style="font-size: 12px">
1. 前端 → 业务后端（JWT）
2. 业务后端 → LangGraph / 模型服务（服务端密钥）
3. 业务后端 → SQL 执行器（内网）
4. 执行器 → 学生独立 schema
          </div>
        </div>

        <div class="card card-pad">
          <strong>上线前检查</strong>
          <div class="small muted" style="margin-top: 8px; line-height: 2">
            关闭执行器公网访问<br />
            配置 HTTPS 与 CORS 白名单<br />
            设置每日提交与沙箱配额<br />
            数据库定时备份
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
