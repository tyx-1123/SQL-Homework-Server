<script setup lang="ts">
import ScoreBreakdown from '../../components/ScoreBreakdown.vue'
import ResultTable from '../../components/ResultTable.vue'
import GradingFeedback from '../../components/GradingFeedback.vue'
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { submissionApi } from '../../api'
import StatusTag from '../../components/StatusTag.vue'
import type { Submission } from '../../types'

const route = useRoute()
const router = useRouter()

const item = ref<Submission | null>(null)
const score = ref(0)
const comment = ref('')
const saving = ref(false)
const saved = ref(false)
const saveError = ref('')
const loadError = ref('')
const reasonRequired = computed(() => item.value?.aiRaw?.missing_deduction_reason ||
  score.value < Math.max(item.value?.score ?? 0, item.value?.aiRaw?.score_total ?? 0))

onMounted(async () => {
  try {
    const data = await submissionApi.detail(String(route.params.id))
    if (!data) throw new Error('提交记录不存在')
    item.value = data
    score.value = data.score ?? 0
    comment.value = data.teacherComment ?? ''
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '无法读取提交'
  }
})

async function save() {
  if (!item.value) return
  saving.value = true
  saved.value = false
  saveError.value = ''
  try {
    item.value = await submissionApi.review(item.value.id, { score: score.value, comment: comment.value })
    saved.value = true
  } catch (error) {
    saveError.value = error instanceof Error ? error.message : '保存失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="item">
    <div class="page-head">
      <div>
        <div class="row" style="gap: 8px">
          <button class="btn btn-ghost btn-sm" @click="router.push('/admin/reviews')">← 返回</button>
          <span class="page-title">{{ item.assignmentTitle }}</span>
          <StatusTag :status="item.status" />
        </div>
        <div class="page-sub">{{ item.studentName }} · {{ item.studentNo }} · {{ item.className }} · 累计提交 {{ item.submissionCount }} 次 · 最后提交于 {{ item.submittedAt }}</div>
      </div>
      <div class="toolbar">
        <span class="small muted">AI 建议得分</span>
        <strong style="font-size: 20px">{{ item.aiRaw?.score_total ?? item.score ?? '—' }}</strong>
      </div>
    </div>

    <div style="display: grid; grid-template-columns: 1.15fr 1fr; gap: 14px">
      <div class="card card-pad">
        <strong>提交内容</strong>
        <pre class="log" style="background: #0f172a; color: #e2e8f0; padding: 14px; border-radius: 8px; margin-top: 10px; max-height: 420px; overflow: auto">{{ item.sqlText }}</pre>
        <div class="small muted" style="margin-top: 8px">
          执行结果与评分明细保存在本次判研记录中
        </div>
      </div>

      <div class="col">
        <div class="card card-pad">
          <strong>AI 判研报告</strong>
          <ScoreBreakdown :raw="item.aiRaw" />
          <div v-if="item.aiRaw?.version" class="small muted">题目版本 {{ item.aiRaw.version }} · {{ item.aiRaw.model }}</div>
          <div v-for="(test, index) in item.aiRaw?.cases" :key="index" class="log">用例 {{ index+1 }} · {{ test.report }}</div>
          <details v-if="item.aiRaw?.result_preview" class="table-wrap">
            <summary>查看学生执行结果</summary>
            <ResultTable :result="item.aiRaw.result_preview" />
          </details>
          <div v-if="item.aiRaw?.review_score_cap != null && item.status === 'needs_review'" class="small" style="color: var(--warn); margin-top: 6px">
            结果待复核：基础分 {{ item.aiRaw.score_before_cap }}，暂定分封顶 {{ item.aiRaw.review_score_cap }}；教师确认后可给出最终分数。
          </div>
          <div v-if="item.aiRaw?.image_verdict === 'unknown'" class="small" style="color: var(--warn); margin-top: 6px">参考结果无法判断，请核对执行结果，并为该作业配置标准 SQL 或预期结果表格。</div>
          <div style="margin-top: 10px">
            <GradingFeedback :stages="item.stages" />
          </div>
        </div>

        <div class="card card-pad">
          <strong>教师复核</strong>
          <div class="field-hint">{{ item.published ? '成绩已发布，保存后将更新学生可见的成绩。' : '确认发布后，学生才能查看成绩、批注和判研报告。' }}</div>
          <div class="field" style="margin-top: 12px">
            <label class="field-label">最终得分</label>
            <input v-model.number="score" type="number" min="0" max="100" class="input" />
          </div>
          <div class="field">
            <label class="field-label">教师批注{{ reasonRequired ? '（必填）' : '' }}</label>
            <textarea v-model="comment" class="textarea" rows="3" :required="reasonRequired"
                      :placeholder="reasonRequired ? '请说明扣分原因或复核依据，并给出修改建议' : '学生可见的批注内容'" />
          </div>
          <div class="field-hint">题目要求未通过时，最终得分须低于 60 分。</div>
          <div v-if="saveError" class="small" style="color: var(--err); margin-top: 8px">{{ saveError }}</div>
          <div class="toolbar">
            <span v-if="saved" class="small" style="color: var(--ok)">成绩已发布</span>
            <div class="spacer" />
            <button class="btn" @click="router.push('/admin/reviews')">取消</button>
            <button class="btn btn-primary" :disabled="saving || ['queued', 'grading'].includes(item.status) || (reasonRequired && !comment.trim())" @click="save">{{ saving ? '发布中…' : item.published ? '更新已发布成绩' : '确认并发布成绩' }}</button>
          </div>
        </div>
      </div>
    </div>
  </div>
  <div v-else-if="loadError" class="empty">
    <p>{{ loadError }}</p>
    <button class="btn" @click="router.push('/admin/reviews')">返回批阅列表</button>
  </div>
  <div v-else class="empty">加载中…</div>
</template>
