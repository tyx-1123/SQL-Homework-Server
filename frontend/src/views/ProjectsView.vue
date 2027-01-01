<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProjectPeriods from '../components/ProjectPeriods.vue'
import ProjectRubric from '../components/ProjectRubric.vue'
import { periodApi, projectApi } from '../api'
import { useAuth } from '../stores/auth'
import type { Period, ProjectPreview, ProjectReport, ProjectRow } from '../types'
import GradingFeedback from '../components/GradingFeedback.vue'
import StatusTag from '../components/StatusTag.vue'

const { isTeacher } = useAuth()
const route = useRoute()
const router = useRouter()
const catalog = computed(() => isTeacher.value && route.query.view !== 'reports' && !route.query.periodId)
const creating = ref(false)
const fetchingPeriods = ref(false)
const periods = ref<Period[]>([])
const periodId = ref('')
const period = computed(() => periods.value.find(p => p.id === periodId.value))
const records = ref<ProjectRow[]>([])
const rows = computed(() => records.value.filter(r => !periodId.value || r.periodId === periodId.value))
const scores = ref<Record<string,number>>({})
const comment = ref('')
const total = computed(() => Math.round(Object.values(scores.value).reduce((n, v) => n + Number(v), 0) * 100) / 100)
function switchPeriod(id: string) {
  periodId.value = id
  preview.value = file.value = undefined
  error.value = requestId = ''
}
function selectPeriod(id: string) {
  if (!isTeacher.value) return switchPeriod(id)
  const query = id ? { periodId: id } : { view: 'reports' }
  if (catalog.value) router.push({ query })
  else router.replace({ query })
}
function published() {
  creating.value = false
  if (catalog.value) loadPeriods()
  else router.push('/admin/projects')
}
async function loadPeriods() {
  fetchingPeriods.value = true
  error.value = ''
  try {
    periods.value = await periodApi.list()
    if (catalog.value) return
    const requested = typeof route.query.periodId === 'string' ? route.query.periodId : ''
    const requestedPeriod = periods.value.find(p => p.id === requested)
    if (isTeacher.value) {
      if (requested && !requestedPeriod) {
        await router.replace({ query: {} })
        return
      }
    } else if (!loaded.value || (periodId.value && !period.value)) {
      switchPeriod(requestedPeriod?.id || periods.value.find(p => p.phase === 'open')?.id || periods.value[0]?.id || '')
    }
    await refresh()
  } catch (e) { failed(e) }
  finally { fetchingPeriods.value = false }
}
const preview = ref<ProjectPreview>()
const file = ref<File>()
const input = ref<HTMLInputElement>()
const keyword = ref('')
const busy = ref(false)
const downloading = ref('')
const loading = ref(false)
const error = ref('')
const selected = ref<ProjectRow>()
const report = ref<ProjectReport>()
const active = computed(() => !isTeacher.value && ['queued', 'running'].includes(rows.value[0]?.status))
const submissionLimit = computed(() => period.value?.attempts ?? rows.value[0]?.submissionLimit ?? 2)
const remaining = computed(() => Math.max(0, submissionLimit.value - rows.value.length))
const loaded = ref(false)
const filtered = computed(() => rows.value.filter(r =>
  [r.studentName, r.studentNo, r.className, r.title].join(' ').toLowerCase().includes(keyword.value.trim().toLowerCase())))
let timer: number | undefined
let stopped = false
let requestId = ''
let revision = ''

function failed(e: unknown) {
  error.value = e instanceof Error ? e.message : '操作失败，请稍后重试'
}
async function refresh() {
  if (loading.value || stopped || catalog.value) return
  window.clearTimeout(timer)
  loading.value = true
  try {
    records.value = await projectApi.list()
    loaded.value = true
    if (selected.value && !rows.value.some(r => r.id === selected.value?.id)) selected.value = undefined
  } catch (e) {
    failed(e)
  } finally {
    loading.value = false
    if (!stopped && !catalog.value && records.value.some(r => ['queued', 'running'].includes(r.status))) {
      timer = window.setTimeout(refresh, 4000)
    }
  }
}
watch(() => route.fullPath, () => {
  if (route.path !== (isTeacher.value ? '/admin/projects' : '/student/projects')) return
  window.clearTimeout(timer)
  selected.value = undefined
  creating.value = false
  keyword.value = ''
  if (isTeacher.value) switchPeriod(typeof route.query.periodId === 'string' ? route.query.periodId : '')
  loadPeriods()
}, { immediate: true })
onUnmounted(() => { stopped = true; window.clearTimeout(timer) })

async function choose() {
  const source = input.value?.files?.[0]
  if (!source || busy.value || !remaining.value) return
  input.value!.value = ''
  file.value = undefined
  preview.value = undefined
  busy.value = true
  error.value = ''
  try {
    if (source.size > 15 * 1024 * 1024) throw new Error('文件超过 15 MB，请压缩图片后重试')
    const parsed = await projectApi.preview(source, periodId.value)
    file.value = source
    preview.value = parsed
    requestId = ''
  } catch (e) {
    failed(e)
  } finally {
    busy.value = false
  }
}

async function submit() {
  const data = preview.value
  if (!data || !file.value || busy.value || active.value || !remaining.value) return
  if (remaining.value === 1 && !window.confirm('这是最后一次提交，教师将只看到本次作业。请确认题目、初始化 SQL 和图片均已核对。确定提交吗？')) return
  busy.value = true
  error.value = ''
  try {
    const current = JSON.stringify([data.title, data.setupSql])
    if (!requestId || current !== revision) {
      requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), n => n.toString(16).padStart(2, '0')).join('')
      revision = current
    }
    // FastAPI treats an empty form field as omitted. Preserve an explicit clear.
    await projectApi.submit(file.value, data.title, data.setupSql || ' ', requestId, periodId.value)
    preview.value = undefined
    file.value = undefined
    loaded.value = false
    await refresh()
  } catch (e) {
    failed(e)
    await refresh()
  } finally {
    busy.value = false
  }
}

async function retry(id: string) {
  busy.value = true
  error.value = ''
  try {
    await projectApi.retry(id)
    await refresh()
  } catch (e) {
    failed(e)
  } finally {
    busy.value = false
  }
}

async function downloadWord(row: ProjectRow, grading = false) {
  downloading.value = row.id + (grading ? '-report' : '')
  error.value = ''
  try {
    await projectApi.downloadWord(row, grading)
  } catch (e) {
    failed(e)
    await refresh()
  } finally {
    downloading.value = ''
  }
}

async function open(row: ProjectRow) {
  busy.value = true
  error.value = ''
  try {
    report.value = await projectApi.report(row.id)
    const data = report.value
    scores.value = data.rubricVersion
      ? Object.fromEntries((data.chapters || []).flatMap(ch => ch.items.map(item => ['item:' + item.name, item.score])))
      : { total: data.score }
    comment.value = data.review?.comment || ''
    selected.value = row
    document.querySelector('.content')?.scrollTo(0, 0)
  } catch (e) {
    failed(e)
    await refresh()
  } finally {
    busy.value = false
  }
}
async function publish() {
  const data = report.value
  const row = selected.value
  if (!data || !row || busy.value) return
  if (Object.values(scores.value).some(v => !Number.isFinite(v))) {
    error.value = '请填写全部评分项'
    return
  }
  if (!window.confirm('确认向 ' + row.studentName + ' 发布 ' + total.value + ' 分？')) return
  busy.value = true
  error.value = ''
  try {
    await projectApi.review(row.id, data.review?.revision || 0, Object.values(scores.value), comment.value)
    await refresh()
    await open(row)
  } catch (e) { failed(e) }
  finally { busy.value = false }
}
</script>

<template>
  <div class="projects" :class="{ catalog }">
    <div class="page-head">
      <div>
        <div class="page-title">{{ selected ? selected.title : isTeacher ? '大作业管理' : '课程大作业' }}</div>
        <div v-if="selected" class="page-sub">{{ selected.studentName }} · 第 {{ selected.submissionCount }} 次提交 · {{ selected.submittedAt }}</div>
        <div v-else-if="catalog" class="page-sub">发布大作业、设置提交时间和次数、上传综合实践报告模板</div>
        <div v-else class="page-sub">{{ isTeacher ? '仅显示每名学生的最新提交。评分完成后可查看报告或下载 Word 评分报告。' : period ? '提交一份综合实践报告，满分 ' + period.maxScore + ' 分。教师复核发布后可查看成绩和报告。' : '选择发布批次，查看评分标准。' }}</div>
      </div>
      <div v-if="selected" class="toolbar">
        <button class="btn" @click="selected = undefined">← 返回列表</button>
        <button v-if="isTeacher" class="btn btn-primary" :disabled="!!downloading" @click="downloadWord(selected, true)">
          {{ downloading === selected.id + '-report' ? '下载中…' : '下载评分报告' }}
        </button>
        <button v-if="isTeacher" class="btn" :disabled="!!downloading" @click="downloadWord(selected)">
          {{ downloading === selected.id ? '下载中…' : '下载 Word 原件' }}
        </button>
      </div>
      <div v-else class="toolbar">
        <input v-if="isTeacher && !catalog" v-model="keyword" class="input search" placeholder="姓名 / 学号 / 班级 / 标题" />
        <button class="btn" :disabled="loading || fetchingPeriods || busy" @click="loadPeriods()">刷新</button>
        <button v-if="isTeacher" class="btn btn-primary" :disabled="creating || fetchingPeriods || busy" @click="creating = true">+ 发布新大作业</button>
      </div>
    </div>
    <p v-if="error" class="issue" role="alert">{{ error }}</p>
    <ProjectPeriods v-if="!selected" v-model:creating="creating" :current="period" :periods="periods" :disabled="busy"
      :catalog="catalog" :loading="fetchingPeriods" @select="selectPeriod" @published="published" @refresh="loadPeriods">
      <nav v-if="isTeacher" class="tabs project-tabs" aria-label="大作业管理">
        <router-link class="tab" :class="{ active: catalog }" to="/admin/projects">已发布的大作业</router-link>
        <router-link class="tab" :class="{ active: !catalog }" to="/admin/projects?view=reports">学生报告</router-link>
      </nav>
    </ProjectPeriods>
    <ProjectRubric v-if="!catalog && !creating && (selected ? report?.rubricVersion : period)"
      :rubric="selected ? report?.rubric : period?.rubric" class="guide" />
    <template v-if="selected && report">
      <div class="card card-pad toolbar summary">
        <div><div class="small muted">{{ report.review ? '教师已发布' : 'AI 暂定 · 未发布' }}</div>
          <strong class="total">{{ report.score }}</strong> / {{ report.maxScore }}</div>
        <div>
          <strong>{{ report.questions.length }} 道题 · {{ report.pending }} 道待复核</strong>
          <div v-if="report.difficultyBonus != null" class="breakdown">
            AI {{ report.chapters?.length ? '六章合计' : '基础均分' }} {{ report.baseScore }}　<strong>难度加分 +{{ report.difficultyBonus }}</strong>
            <span v-if="report.baseScore + report.difficultyBonus > 100">（总分封顶 100）</span>
          </div>
          <div v-if="report.rubricVersion" class="small muted">评分项合计 {{ report.score }} 分。单题诊断分不重复计入总分。</div>
          <div v-else-if="report.chapters?.length" class="small muted">查询任务等权计入第 4 章。单题低分不限制整份总分。</div>
          <div v-else class="small muted">每题占 {{ (100 / report.questions.length).toFixed(2) }}%，单题低分不限制整份总分。</div>
          <div v-if="report.prefix" class="small">个人库表名前缀 <code>{{ report.prefix }}</code> · 结果表 <code>{{ report.prefix }}question_results</code></div>
        </div>
      </div>
      <section v-if="report.review" class="card card-pad summary">
        <strong>教师复核 · 第 {{ report.review.revision }} 版</strong>　{{ report.review.reviewer }} · {{ report.review.time.replace('T',' ') }}　AI 原分 {{ report.review.aiScore }}
        <p v-if="report.review.comment" style="white-space:pre-wrap">{{ report.review.comment }}</p>
      </section>
      <form v-if="isTeacher" class="card card-pad summary" @submit.prevent="publish">
        <div class="toolbar">
          <strong>复核总分 {{ total }} / {{ report.maxScore }}</strong>
          <span v-if="report.rubricVersion" class="small muted">可在下方逐项改分，请对照原件核查 E-R 图和未执行的代码。</span>
          <input v-else class="input" aria-label="复核总分" type="number" step="0.01" min="0" :max="report.maxScore" v-model.number="scores.total" required style="width:100px" />
        </div>
        <textarea v-model="comment" class="input" style="width:100%;height:72px;margin:12px 0" maxlength="1000" placeholder="教师意见，改分时请说明具体评分项和依据"></textarea>
        <button class="btn btn-primary" :disabled="busy">{{ report.review ? '更新已发布成绩' : '确认并发布成绩' }}</button>
      </form>
      <template v-if="report.chapters?.length">
        <div class="section-title">{{ report.rubricVersion ? '综合实践评分报告 · 分项得分' : '综合实践报告 · 章节评分' }}</div>
        <p class="small muted">建库、触发器、账户和授权依据报告材料核验。完整存储程序不在平台运行。查询截图在本地识别文字。</p>
        <details v-for="(ch,i) in report.chapters" :key="ch.title" class="card question" :open="!!report.rubricVersion || ch.review">
          <summary><span class="index">{{ i+1 }}</span>{{ ch.title }}<span class="spacer" />
            <StatusTag v-if="ch.review" status="needs_review" /><strong>{{ ch.score }} / {{ ch.weight }}</strong>
          </summary>
          <div class="body">
            <p v-if="!ch.items.length">各题平均分按 40% 折算。详见下方查询任务。</p>
            <p v-for="item in ch.items" :key="item.name" class="mark">
              <strong>{{ item.name }}　{{ item.score }}/{{ item.maximum }}</strong>
              <span v-if="item.score < item.maximum" class="tag warn">扣 {{ Number((item.maximum - item.score).toFixed(2)) }} 分</span>
              <label v-if="isTeacher && report.rubricVersion">复核分
                <input class="input" style="width:90px" type="number" min="0" :max="item.maximum" step="0.01" v-model.number="scores['item:' + item.name]" />
              </label>
              <span><template v-if="item.description">评分细则　{{ item.description }}<br /></template>AI{{ item.aiScore != null ? ' 原分 ' + item.aiScore : '' }} · {{ item.comment }}</span>
            </p>
          </div>
        </details>
        <div class="section-title">{{ report.rubricVersion ? '查询任务诊断 · 仅供复核' : '第 4 章 · 查询任务明细' }}</div>
      </template>
      <p v-if="report.diagnosticVersion === 1" class="guide">历史诊断保留原评分和评语。补充的执行记录只供复核，未重新计分。</p>
      <details v-for="(q, i) in report.questions" :key="i" class="card question" :open="i === 0 || q.status === 'needs_review'">
        <summary><span class="index">{{ i+1 }}</span>{{ q.title }}
          <span class="spacer" /><span v-if="report.review && q.status === 'needs_review'" class="tag">已复核</span><StatusTag v-else :status="q.status" /><strong>{{ q.score }} / 100</strong>
        </summary>
        <div class="body">
          <p v-if="q.verification" class="small verification">{{ q.verification }}</p>
          <p v-if="q.difficulty" class="small breakdown">
            <strong>{{ q.difficulty.level }} · 难度分 {{ q.difficulty.points }}/5</strong>　{{ q.difficulty.reason }}
          </p>
          <p v-for="note in q.notes" :key="note" class="small muted">{{ note }}</p>
          <GradingFeedback :stages="q.stages" />
        </div>
      </details>
    </template>
    <template v-else-if="!catalog">
      <section v-if="!isTeacher && loaded && period" class="card card-pad upload-panel">
        <div class="quota" role="status">
          <strong>累计限交 {{ submissionLimit }} 次 · 剩余 {{ remaining }} 次</strong>
          <span v-if="!remaining">提交次数已用完，可在下方查看记录。判研异常时可重试原任务。</span>
          <span v-else-if="period.phase !== 'open'">{{ period.phase === 'upcoming' ? '尚未开始，开始后请刷新。' : '提交已截止，如需延期请联系教师。' }}</span>
          <span v-else-if="active">正在判研，请等待本次完成。</span>
          <span v-else>预览和异常重试不占次数，教师只看最后一次提交。</span>
        </div>
        <template v-if="remaining && period.phase === 'open'">
          <input ref="input" type="file" hidden accept=".docx" @change="choose" />
          <div class="toolbar">
            <div>
              <strong>{{ file?.name || '上传综合实践报告' }}</strong>
              <p class="small muted">上传一份 .docx 文件，最大 15 MB。第 4 章可填写 1 至 20 项任务。预览时不会执行 SQL 或调用模型。</p>
            </div>
            <div class="spacer" />
            <button class="btn btn-primary" :disabled="busy || active" @click="input?.click()">{{ busy ? '处理中…' : preview ? '更换文档' : '选择 Word 文件' }}</button>
          </div>
          <details class="guide" :open="!preview && !rows.length">
            <summary>文档怎么写</summary>
            <ol>
              <li>按综合实践报告模板填写六章。请在第 1 章补充数据字典，保留 E-R 图、建表、触发器、数据插入和权限设计材料。</li>
              <li>每道查询题依次写「4.1 任务1」「4.1.1 任务描述」「4.1.2 任务实现」，后面放 SQL 文本和运行截图。后续题按 4.2、4.3 编号。</li>
              <li>按题号顺序共用数据，每题用查询展示结果。回滚题先查询再回滚。评分后可在个人库查看带独立前缀的数据表。</li>
            </ol>
          </details>
          <template v-if="preview">
            <div class="guide">
              <strong>综合实践报告 · 六章识别结果 · 满分 {{ preview.maxScore }} 分</strong>
              <div v-for="(ch,i) in preview.chapters" :key="ch.title" class="chapter-line">
                <span>{{ i+1 }}. {{ ch.title }}</span>
                <span>{{ ch.lines ? '已识别正文' : '缺少正文' }} · {{ ch.images }} 张图</span>
              </div>
              <p>下方仅提取建表和插入语句。请勿在初始化框中加入建库、切换数据库、存储程序或授权语句。提交前请移除真实账号、密码和联系方式。</p>
            </div>
            <label class="field"><span class="field-label">大作业名称</span>
              <input v-model="preview.title" class="input" maxlength="160" :disabled="busy" /></label>
            <label class="field"><span class="field-label">初始化 SQL · 每份报告只执行一次</span>
              <textarea v-model="preview.setupSql" rows="6" spellcheck="false" class="textarea mono" :disabled="busy"
                        placeholder="在此补充 CREATE TABLE、INSERT 等语句。如果已在第一题中建表，可留空。" /></label>
            <p v-if="!preview.setupSql.trim()" class="notice">本次从空库开始。若小题依赖已有表，请先补充初始化 SQL。</p>
            <p v-for="msg in preview.warnings" :key="msg" class="notice">{{ msg }}</p>
            <div class="section-title">已识别 {{ preview.questions.length }} 道题 · 展开核对</div>
            <details v-for="(q, i) in preview.questions" :key="i" class="question card">
              <summary><span class="index">{{ i+1 }}</span>{{ q.title }}<span class="spacer" />
                <span class="small muted">{{ q.documentOnly ? '材料核验，可提取时验证局部查询' : '隔离库执行' }} · 结果图 {{ q.images.length }}</span></summary>
              <div class="body">
                <p>{{ q.requirement }}</p>
                <pre class="log mono">{{ q.sql }}</pre>
                <div class="pictures">
                  <img v-for="(img, j) in q.images" :key="j" :src="img" alt="结果图" />
                </div>
              </div>
            </details>
            <div class="toolbar actions">
              <span class="small muted">整份计 1 次提交。模型核验报告正文、SQL、截图识别文字和运行结果。</span>
              <div class="spacer" />
              <button class="btn" :disabled="busy" @click="preview = undefined; file = undefined">取消</button>
              <button class="btn btn-primary" :disabled="busy || loading || active || !preview.title.trim()" @click="submit">{{ remaining === 1 ? '最后一次提交' : '确认提交判研' }}</button>
            </div>
          </template>
        </template>
      </section>
      <div class="section-title">{{ isTeacher ? '学生报告' : '我的提交' }} · {{ filtered.length }} 份</div>
      <div class="card table-wrap">
        <div v-if="!filtered.length" class="empty">{{ loading || fetchingPeriods ? '读取中…' : isTeacher && period && !rows.length ? '该大作业暂无学生提交' : isTeacher ? '暂无符合条件的报告' : '还没有提交大作业' }}</div>
        <table v-else class="table">
          <thead><tr><th v-if="isTeacher">学生</th><th>大作业</th><th>{{ isTeacher ? '提交次数' : '提交版本' }}</th><th>提交时间</th><th>判研状态</th><th>总分</th><th>操作</th></tr></thead>
          <tbody><tr v-for="row in filtered" :key="row.id">
            <td v-if="isTeacher">{{ row.studentName }}<div class="small muted">{{ row.className }} · {{ row.studentNo }}</div></td>
            <td><strong>{{ row.title }}</strong><div class="small muted">{{ row.periodName || '历史提交' }} · {{ row.questionCount }} 道题</div></td>
            <td>{{ isTeacher ? row.submissionCount + ' 次' : '第 ' + row.submissionCount + ' 次' }}</td>
            <td>{{ row.submittedAt }}</td>
            <td><span v-if="row.published" class="tag ok">成绩已发布</span>
              <span v-else-if="isTeacher && row.score != null" class="tag warn">{{ row.status === 'needs_review' ? '待复核' : '待发布' }}</span>
              <StatusTag v-else :status="row.status" />
              <div v-if="row.score == null && (row.progress || row.status === 'error')" class="small muted progress">{{ isTeacher && row.status === 'error' ? '可重试原任务' : row.progress }}</div>
            </td>
            <td>
              <strong v-if="(isTeacher || row.published) && row.score != null">{{ row.score }} / {{ row.maxScore }}</strong>
              <span v-else-if="!isTeacher && row.status === 'needs_review'" class="muted">待老师查看</span>
              <span v-else>—</span>
            </td>
            <td><div class="toolbar">
              <button v-if="(isTeacher || row.published) && row.score != null" class="btn btn-sm" :disabled="busy" @click="open(row)">查看评分报告</button>
              <button v-else-if="(isTeacher || row.id === rows.find(r => r.periodId === row.periodId && r.classId === row.classId)?.id) && row.status === 'error'" class="btn btn-sm" :disabled="busy" @click="retry(row.id)">重新判研</button>
              <span v-else-if="!isTeacher" class="muted">—</span>
              <button v-if="isTeacher && row.score != null" class="btn btn-sm" :disabled="!!downloading" @click="downloadWord(row, true)">
                {{ downloading === row.id + '-report' ? '下载中…' : '下载评分报告' }}
              </button>
              <button v-if="isTeacher" class="btn btn-sm" :disabled="!!downloading" @click="downloadWord(row)">
                {{ downloading === row.id ? '下载中…' : '下载 Word 原件' }}
              </button>
            </div></td>
          </tr></tbody>
        </table>
      </div>
    </template>
  </div>
</template>

<style scoped>
.projects { max-width: 1140px; margin: 0 auto; overflow-wrap: anywhere; }
.projects.catalog { max-width: none; }
.project-tabs { background: transparent; margin-bottom: 16px; padding: 0; }
.upload-panel { border-top: 3px solid var(--primary); }
.quota { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 16px; font-size: 13px; color: var(--ink-2); }
.quota strong, .breakdown strong { color: var(--primary); }
.quota:not(:last-child) { margin-bottom: 16px; }
.breakdown { font-size: 13px; margin: 5px 0; }
.search { width: 230px; }
.guide { margin: 16px 0; padding: 12px 16px; background: var(--primary-soft); border-radius: 8px; color: var(--ink-2); font-size: 13px; }
.guide summary { color: var(--primary); font-weight: 600; cursor: pointer; }
.chapter-line, .mark { display:flex; gap: 8px; flex-wrap:wrap; align-items:baseline; padding: 6px 0; }
.chapter-line { justify-content:space-between; border-bottom:1px solid var(--line); }
.mark span:last-child { flex:1 1 300px; }
.guide p, .section-title + p { margin:10px 0; }
.guide ol { margin: 8px 0 0; padding-left: 20px; line-height: 1.9; }
.guide.rubric { margin-top: 0; }
@media (max-width: 760px) {
  .projects .page-head { flex-wrap: wrap; gap: 10px; }
}
.section-title { margin: 22px 0 10px; font-weight: 600; }
.issue, .notice { color: var(--warn); font-size: 13px; margin-bottom: 8px; }
.issue { color: var(--err); }
.question { margin-bottom: 10px; box-shadow: none; }
.question summary { display: flex; align-items: center; gap: 12px; cursor: pointer; padding: 14px; font-weight: 600; }
.question summary::after { content: '⌄'; color: var(--muted); }
.question[open] summary::after { transform: rotate(180deg); }
.index { background: var(--primary-soft); color: var(--primary); min-width: 26px; padding: 2px; text-align: center; border-radius: 6px; }
.body { border-top: 1px solid var(--line); padding: 14px; }
.body pre { max-height: 300px; overflow: auto; }
.body p { margin-bottom: 10px; }
.pictures { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,320px),1fr)); gap: 12px; }
.pictures img { width: 100%; }
.actions { margin-top: 18px; }
.verification { margin: 0 0 10px; color: var(--ink-2); font-weight: 600; }
.progress { max-width: 260px; }
.summary { gap: 28px; margin-bottom: 16px; }
.total { font-size: 28px; color: var(--primary); }
</style>
