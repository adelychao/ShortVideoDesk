<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RouterLink } from 'vue-router'
import { ApiError, api } from '../api/client'
import doubaoLogo from '../assets/doubao-logo.jpg'
import type { ConfigResponse, KnowledgeCardExecution, LocalDoubaoModelsResponse, LocalDoubaoStatus, TaskArtifact } from '../api/types'

const props = defineProps<{ taskId: string; artifacts: TaskArtifact[]; taskStatus: string }>()
const emit = defineEmits<{ (event: 'updated'): void }>()
const dialog = ref<HTMLDialogElement | null>(null)
const config = ref<ConfigResponse | null>(null)
const transcriptId = ref('')
const confirmed = ref(false)
const execution = ref<KnowledgeCardExecution>('cloud_api')
const doubaoStatus = ref<LocalDoubaoStatus | null>(null)
const doubaoModels = ref<LocalDoubaoModelsResponse | null>(null)
const doubaoLoading = ref(false)
const doubaoError = ref('')
const busy = ref(false)
const error = ref('')
const message = ref('')
const selectedId = ref('')
const sections = ref<Array<{ kind: string; present: boolean; source_excerpt: string | null; analysis: string; source_artifact_id: string; verified?: boolean }>>([])
const selectedEvidence = ref<number | null>(null)
const evidenceSource = ref('')
const sortNewest = (a: TaskArtifact, b: TaskArtifact) => b.created_at.localeCompare(a.created_at)
const transcripts = computed(() => props.artifacts.filter(a => ['transcript', 'transcript_draft', 'transcript_revision'].includes(a.kind) && a.file_available !== false).sort(sortNewest))
const defaultTranscript = computed(() => {
  const newest = (items: TaskArtifact[]) => [...items].sort(sortNewest)[0]
  return newest(transcripts.value.filter(a => a.kind === 'transcript_revision' && a.metadata.human_edited === true))
    ?? newest(transcripts.value.filter(a => a.kind === 'transcript_draft'))
    ?? newest(transcripts.value.filter(a => a.kind === 'transcript'))
    ?? transcripts.value[0]
})
const history = computed(() => props.artifacts.filter(a => a.kind === 'structure_analysis_json').sort(sortNewest))
const canStart = computed(() => transcripts.value.length > 0 && !['queued', 'running', 'awaiting_authorization', 'cancelled'].includes(props.taskStatus))
const provider = computed(() => config.value?.settings.model_provider ?? '')
const model = computed(() => config.value?.settings.model_id ?? '')
const doubaoModel = computed(() => doubaoModels.value?.selected_model_id ?? '')
const doubaoModelName = computed(() => doubaoModels.value?.items.find(item => item.id === doubaoModel.value)?.name || doubaoModel.value)
const doubaoReady = computed(() => doubaoStatus.value?.status === 'ready' && Boolean(doubaoModel.value))
const selectedResult = computed(() => history.value.find(a => a.id === selectedId.value))
const markdown = computed(() => props.artifacts.find(a => a.kind === 'analysis' && a.metadata.raw_artifact_id === selectedId.value))

function label(a: TaskArtifact): string {
  const type = a.kind === 'transcript_revision' ? '人工校对版' : a.kind === 'transcript_draft' ? '转写校对草稿（可能包含 OCR）' : a.kind === 'transcript' ? '语音转写' : '画面文字'
  return `${type} · v${a.version} · ${new Date(a.created_at).toLocaleString()}`
}
async function openSettings(): Promise<void> {
  error.value = ''; message.value = ''; confirmed.value = false
  execution.value = 'cloud_api'; doubaoStatus.value = null; doubaoModels.value = null; doubaoError.value = ''
  transcriptId.value = defaultTranscript.value?.id ?? ''
  try {
    config.value = await api.getConfig()
    dialog.value?.showModal()
    void loadDoubaoAgent()
  }
  catch (cause) { error.value = cause instanceof ApiError ? cause.message : '无法读取模型设置。' }
}
async function loadDoubaoAgent(): Promise<void> {
  doubaoLoading.value = true; doubaoError.value = ''
  try {
    doubaoStatus.value = await api.getLocalDoubaoStatus()
    if (doubaoStatus.value.status !== 'ready') {
      doubaoError.value = doubaoStatus.value.message
      return
    }
    doubaoModels.value = await api.getLocalDoubaoModels()
    if (!doubaoModels.value.selected_model_id) doubaoError.value = '豆包 CLI 没有可用的默认模型，请先到本机 AI 智能体设置中选择模型。'
  } catch (cause) {
    doubaoError.value = cause instanceof ApiError ? cause.message : '无法读取豆包 CLI 状态。'
  } finally { doubaoLoading.value = false }
}
async function submit(): Promise<void> {
  const local = execution.value === 'doubao_cli'
  if (!confirmed.value || !transcriptId.value || (local ? !doubaoReady.value : !provider.value || !model.value) || busy.value) return
  busy.value = true; error.value = ''; message.value = ''
  try {
    await api.generateStructure(
      props.taskId,
      transcriptId.value,
      null,
      local ? 'doubao_cli' : provider.value,
      local ? doubaoModel.value : model.value,
      execution.value,
    )
    dialog.value?.close(); message.value = '已创建按需分析步骤，请在任务进度中查看状态。'; emit('updated')
  } catch (cause) { error.value = cause instanceof ApiError ? cause.message : '无法创建结构分析。' }
  finally { busy.value = false }
}
async function showResult(id: string): Promise<void> {
  error.value = ''; selectedEvidence.value = null; evidenceSource.value = ''
  try {
    const result = await api.getTextArtifact(id)
    const parsed: unknown = JSON.parse(result.content)
    if (!parsed || typeof parsed !== 'object' || !('sections' in parsed) || !Array.isArray(parsed.sections)) throw new Error('invalid')
    sections.value = parsed.sections; selectedId.value = id
  } catch (cause) { error.value = cause instanceof ApiError ? cause.message : '分析文件无法读取或格式无效。' }
}
async function showEvidence(index: number): Promise<void> {
  if (selectedEvidence.value === index) { selectedEvidence.value = null; evidenceSource.value = ''; return }
  selectedEvidence.value = index; evidenceSource.value = ''; error.value = ''
  const resultId = selectedId.value
  try { const source = await api.getTextArtifact(sections.value[index].source_artifact_id); if (selectedId.value === resultId && selectedEvidence.value === index) evidenceSource.value = source.content }
  catch (cause) { error.value = cause instanceof ApiError ? cause.message : '无法读取来源文本。' }
}
async function openFile(reveal = false): Promise<void> {
  if (!markdown.value) return
  try { await api.openArtifact(markdown.value.id, reveal) }
  catch (cause) { error.value = cause instanceof ApiError ? cause.message : '无法打开分析文档。' }
}
watch(() => props.taskId, () => { selectedId.value = ''; sections.value = []; error.value = ''; message.value = '' })
watch([execution, transcriptId], () => { confirmed.value = false })
</script>

<template>
  <section class="structure-panel" aria-labelledby="structure-title">
    <div class="panel-head"><div><h2 id="structure-title">内容结构分析</h2><p>按需分析开头、观点、论证与结尾，帮助学习表达方式。</p></div><button class="button button-secondary button-small" type="button" :disabled="!canStart" @click="openSettings">分析内容结构</button></div>
    <p v-if="!transcripts.length" class="helper">暂无可用转写；先完成语音转写。历史分析仍可查看。</p>
    <p v-else-if="!canStart" class="helper">任务正在执行或已取消，暂不能追加分析。</p>
    <p v-if="message" class="helper" role="status">{{ message }}</p>
    <p v-if="error && !dialog?.open" class="info-box form-error" role="alert">{{ error }}</p>
    <details v-if="history.length"><summary>历史分析记录 · {{ history.length }} 项</summary><div v-for="item in history" :key="item.id" class="structure-history"><span>{{ new Date(item.created_at).toLocaleString() }} · {{ item.metadata.provider_id === 'doubao_cli' ? '豆包 CLI' : item.metadata.provider_id || '云端模型' }} · {{ item.metadata.model_id || '模型未记录' }}</span><button class="text-button" type="button" @click="showResult(item.id)">查看</button></div></details>
    <p v-else class="helper">暂无分析记录。</p>
    <div v-if="selectedResult" class="structure-result">
      <div class="panel-head"><div><h3>结构分析结果</h3><p>来源无法核对的模型引用需人工确认，不视为原文。</p></div><div class="button-row"><button class="text-button" type="button" :disabled="!markdown" @click="openFile()">打开文档</button><button class="text-button" type="button" :disabled="!markdown" @click="openFile(true)">打开目录</button></div></div>
      <div v-for="(section, index) in sections" :key="index" class="structure-row"><strong>{{ section.kind }}</strong><span>{{ section.present ? section.analysis : '未识别到' }}</span><span>{{ !section.present ? '' : section.verified === true ? '已匹配原文' : '待核对' }} <button v-if="section.present" class="text-button" type="button" @click="showEvidence(index)">{{ selectedEvidence === index ? '收起' : '查看来源' }}</button></span><div v-if="selectedEvidence === index" class="structure-evidence">来源产物 ID：{{ section.source_artifact_id }}<br>{{ section.verified === true ? '已匹配的片段' : '模型引用（未确认是原文）' }}：{{ section.source_excerpt || '未提供' }}<p>来源文本</p><pre>{{ evidenceSource || '暂无可显示的来源文本' }}</pre></div></div>
    </div>
    <dialog ref="dialog" class="structure-dialog" @cancel="error = ''">
      <div class="panel-head"><div><h2>分析内容结构</h2></div><button class="text-button" type="button" aria-label="关闭" :disabled="busy" @click="dialog?.close()">✕</button></div>
      <label class="form-label" for="structure-transcript">转写来源</label><select id="structure-transcript" v-model="transcriptId" class="select-control"><option v-for="item in transcripts" :key="item.id" :value="item.id">{{ label(item) }}</option></select>
      <fieldset class="structure-execution">
        <legend class="form-label">分析执行端</legend>
        <label class="structure-execution-option" :class="{ 'is-selected': execution === 'cloud_api' }">
          <input v-model="execution" type="radio" name="structure-execution" value="cloud_api" />
          <span><strong>云端模型</strong><small>{{ provider || '未配置' }} · {{ model || '未配置' }}</small></span>
        </label>
        <label class="structure-execution-option" :class="{ 'is-selected': execution === 'doubao_cli', 'is-unavailable': !doubaoReady }">
          <input v-model="execution" type="radio" name="structure-execution" value="doubao_cli" :disabled="!doubaoReady" />
          <span><strong class="structure-execution-title"><img :src="doubaoLogo" class="structure-execution-logo" alt="" aria-hidden="true" />本机 AI 智能体 · 豆包</strong><small>{{ doubaoLoading ? '正在检查登录和模型…' : doubaoReady ? `当前模型：${doubaoModelName}` : '当前不可用' }}</small></span>
        </label>
      </fieldset>
      <p v-if="doubaoLoading" class="helper" role="status">正在检查本机豆包 CLI 状态…</p>
      <p v-else-if="!doubaoReady" class="helper" role="status">本机智能体当前不可用：{{ doubaoError || '请检查豆包 CLI 安装和登录状态。' }}</p>
      <RouterLink :to="{ name: 'settings', query: { tab: execution === 'doubao_cli' || !doubaoReady ? 'agents' : 'models' } }" class="text-button">{{ execution === 'doubao_cli' || !doubaoReady ? '本机 AI 智能体设置 →' : '云端模型设置 →' }}</RouterLink>
      <label class="consent-check"><input v-model="confirmed" type="checkbox" /><span>{{ execution === 'doubao_cli' ? '我确认将所选文本发送给豆包 CLI，实际用量和费用未知。' : '我确认将所选文本发送至上述云端模型服务商。' }}</span></label>
      <p v-if="error" class="info-box form-error" role="alert">{{ error }}</p>
      <div class="button-row"><button class="button" type="button" :disabled="busy || !confirmed || (execution === 'cloud_api' && (!provider || !model)) || (execution === 'doubao_cli' && !doubaoReady) || !transcriptId" @click="submit">{{ busy ? '正在创建…' : '开始分析' }}</button><button class="button button-secondary" type="button" :disabled="busy" @click="dialog?.close()">取消</button></div>
    </dialog>
  </section>
</template>

<style scoped>
.structure-panel { border-top: 1px solid var(--line); margin-top: 1rem; padding-top: 1rem; }
.structure-history, .structure-row { display: grid; grid-template-columns: 1fr auto; gap: .5rem; padding: .6rem 0; border-bottom: 1px solid var(--line); }
.structure-result { margin-top: 1rem; }.structure-row { grid-template-columns: 6rem 1fr auto; }.structure-evidence { grid-column: 1 / -1; white-space: pre-wrap; overflow-wrap: anywhere; }.structure-evidence pre { max-height: 14rem; overflow: auto; white-space: pre-wrap; }
.structure-dialog { width: min(620px, calc(100vw - 2rem)); border: 0; border-radius: 10px; padding: 1.4rem; }.structure-dialog::backdrop { background: #1c293a88; }
.structure-execution { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; border: 0; margin: 12px 0 8px; padding: 0; min-width: 0; }
.structure-execution legend { margin-bottom: 6px; }
.structure-execution-option { display: flex; align-items: flex-start; gap: 8px; min-width: 0; padding: 10px; border: 1px solid var(--line); border-radius: 8px; cursor: pointer; }
.structure-execution-option.is-selected { border-color: var(--pine); background: var(--pine-soft); }
.structure-execution-option.is-unavailable { color: var(--text-tertiary); cursor: not-allowed; }
.structure-execution-option input { flex: 0 0 auto; margin-top: 3px; accent-color: var(--pine); }
.structure-execution-option span { display: grid; gap: 3px; min-width: 0; }
.structure-execution-option strong { color: var(--text-primary); font-size: var(--fs-body); font-weight: var(--fw-medium); }
.structure-execution-title { display: flex; align-items: center; gap: 6px; }
.structure-execution-logo { width: 20px; height: 20px; flex: 0 0 auto; border-radius: 50%; object-fit: cover; }
.structure-execution-option small { color: var(--text-tertiary); font-size: var(--fs-body-sm); overflow-wrap: anywhere; }
/* 排版系统 v2；作者：zhw；日期：2026-11-28 00:25:05。 */
.structure-dialog .helper, .structure-dialog .consent-check { font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.structure-dialog .form-label { font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); }
@media (max-width: 650px) { .structure-row { grid-template-columns: 1fr; } }
@media (max-width: 520px) { .structure-execution { grid-template-columns: minmax(0, 1fr); } }
</style>
