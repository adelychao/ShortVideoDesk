<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { ElTooltip } from 'element-plus'
import 'element-plus/es/components/tooltip/style/css'
import type { CommentCollectionState, TaskArtifact, TaskConsentRecord, TaskDetail, TaskRecord, TaskStep, TaskTranscriptionConfig } from '../api/types'
import TranscriptionRetrySettings from './TranscriptionRetrySettings.vue'

const props = defineProps<{
  task: TaskRecord
  artifacts: TaskArtifact[]
  consents: TaskConsentRecord[]
  modelRuns: TaskDetail['model_runs']
  textAiExecution: TaskDetail['text_ai_execution']
  knowledgeCardExecution: TaskDetail['knowledge_card_execution']
  transcriptionConfig: TaskTranscriptionConfig
  commentState: CommentCollectionState | null
  busy?: boolean
}>()

const emit = defineEmits<{
  (event: 'retry', stepId: string, ocrAction?: 'continue' | 'restart', transcriptionAuthorized?: boolean, downloadQuality?: '720p', knowledgeCardCliAuthorized?: boolean, textAiCliAuthorized?: boolean): void
  (event: 'skip', stepId: string): void
  (event: 'reauthorize-comments', stepId: string, artifactId: string): void
  (event: 'reconfigure-comments', stepId: string, input: { sort_order: 'likes_desc' | 'time_desc' | 'time_asc'; include_replies: boolean; reanalyze_comments: boolean }): void
  (event: 'view-model-runs'): void
}>()
const authorizeUpdatedComments = ref(false)
const retryApprovedStepId = ref('')
const commentSettingsDialog = ref<HTMLDialogElement | null>(null)
const commentSettingsStepId = ref('')
const commentSortOrder = ref<CommentCollectionState['sort_order']>('likes_desc')
const commentIncludeReplies = ref(false)
const commentReanalyze = ref(false)
const currentTime = ref(Date.now())
let downloadClock: ReturnType<typeof setInterval> | undefined
watch(
  () => props.task.steps.some((step) => step.kind === 'download' && step.status === 'running'),
  (running) => {
    if (downloadClock) clearInterval(downloadClock)
    downloadClock = undefined
    if (running) downloadClock = setInterval(() => { currentTime.value = Date.now() }, 5000)
  },
  { immediate: true },
)
onUnmounted(() => { if (downloadClock) clearInterval(downloadClock) })
watch(() => props.task.id, () => {
  retryApprovedStepId.value = ''
  authorizeUpdatedComments.value = false
})

const stepLabels: Record<string, string> = {
  download: '下载视频与封面', import: '导入本地媒体', transcribe: '语音转文字', ocr: '字幕 OCR',
  comments: '采集公开评论', analyze_comments: '筛选评论', analyze_structure: '拆解内容结构',
  knowledge_cards: '生成知识卡', generate_scripts: '生成口播稿', index: '建立本地索引',
  write_obsidian: '写入知识库',
}

const statusLabels: Record<string, string> = {
  queued: '排队中', running: '处理中', interrupted: '已中断', completed: '已完成', partial: '部分完成',
  failed: '失败', blocked: '受阻', cancelled: '已取消', skipped: '已跳过', pending: '等待中', awaiting_authorization: '等待图片授权',
}

function label(value: string): string {
  return statusLabels[value] ?? '未知状态'
}

function hasUnsuccessfulDependency(step: TaskStep, task: TaskRecord, visited = new Set<string>()): boolean {
  for (const dependencyId of step.depends_on) {
    if (visited.has(dependencyId)) continue
    visited.add(dependencyId)
    const dependency = task.steps.find((candidate) => candidate.id === dependencyId)
    if (!dependency) continue
    if (['failed', 'blocked', 'interrupted', 'cancelled'].includes(dependency.status)) return true
    if (hasUnsuccessfulDependency(dependency, task, visited)) return true
  }
  return false
}

function stepStatusLabel(step: TaskStep, task: TaskRecord): string {
  if (step.kind === 'ocr' && step.status === 'awaiting_authorization') return '等待继续'
  if (step.status === 'queued' && hasUnsuccessfulDependency(step, task)) return '未执行（前置步骤未完成）'
  return label(step.status)
}

function stepLabel(step: TaskStep): string {
  if (isDoubaoTextAiStep(step)) {
    return `${stepLabels[step.kind]} · 豆包`
  }
  return stepLabels[step.kind] ?? step.kind
}

function stepConsent(step: TaskStep): TaskConsentRecord | undefined {
  const matchesScope = (consent: TaskConsentRecord) => consent.step_kind === step.kind
    && consent.authorized
    && JSON.stringify(consent.artifact_ids) === JSON.stringify(step.input_artifact_ids)
  const scopedConsent = [...props.consents].reverse().find(matchesScope)
  if (scopedConsent || step.kind === 'analyze_structure') return scopedConsent
  return [...props.consents].reverse().find((consent) => consent.step_kind === step.kind && consent.authorized)
}

function isDoubaoTextAiStep(step: TaskStep): boolean {
  if (step.kind === 'knowledge_cards') return props.knowledgeCardExecution === 'doubao_cli'
  if (step.kind === 'analyze_structure') return stepConsent(step)?.provider_id === 'doubao_cli'
  return ['analyze_comments', 'generate_scripts'].includes(step.kind) && props.textAiExecution === 'doubao_cli'
}

function stepMessage(step: TaskStep): string | null {
  if (isDoubaoTextAiStep(step) && step.status === 'running') {
    return '豆包正在处理本步骤…'
  }
  if (step.kind === 'ocr' && step.status === 'awaiting_authorization') return '关键帧已生成，继续后将发送给云端模型识别。'
  return step.message
}

function cssStatus(value: string): string {
  if (value === 'completed') return 'completed'
  if (['failed', 'blocked'].includes(value)) return 'failed'
  if (['queued', 'running', 'interrupted', 'partial', 'cancelled', 'awaiting_authorization'].includes(value)) return 'warn'
  return ''
}

function artifactNames(ids: string[], artifacts: TaskArtifact[]): string {
  if (!ids.length) return '无'
  let chunks = 0
  let internal = 0
  const names: string[] = []
  for (const id of ids) {
    const artifact = artifacts.find((item) => item.id === id)
    if (artifact?.kind === 'asr_audio_chunk') { chunks++; continue }
    if (artifact && (artifact.kind === 'metadata' || artifact.name === 'metadata.md' || artifact.kind.endsWith('_raw') || artifact.kind.endsWith('_json'))) { internal++; continue }
    names.push(artifact?.name ?? `产物 ${id.slice(0, 8)}`)
  }
  if (chunks) names.push(`语音处理分片（${chunks} 段）`)
  if (internal) names.push(`内部处理记录（${internal} 项）`)
  return names.join('、')
}

function outputArtifactNames(step: TaskStep, ids: string[], artifacts: TaskArtifact[]): string {
  if (step.kind !== 'knowledge_cards') return artifactNames(ids, artifacts)
  const cards = ids
    .map((id) => artifacts.find((artifact) => artifact.id === id))
    .filter((artifact): artifact is TaskArtifact => artifact?.kind === 'knowledge_card')
  return cards.length ? cards.map((artifact) => artifact.name).join('、') : '暂无知识卡'
}

function inputArtifactIds(step: TaskStep): string[] {
  if (step.input_artifact_ids.length) return step.input_artifact_ids
  const latestRun = props.modelRuns
    .filter((run) => run.step_id === step.id && run.artifact_ids.length > 0)
    .sort((left, right) => right.created_at.localeCompare(left.created_at))[0]
  return latestRun?.artifact_ids ?? []
}

function dependencyNames(ids: string[], task: TaskRecord): string {
  if (!ids.length) return '无'
  return ids.map((id) => {
    const dependency = task.steps.find((step) => step.id === id)
    return dependency ? stepLabels[dependency.kind] ?? dependency.kind : '未知前置步骤'
  }).join('、')
}

function canRetry(step: TaskStep, taskStatus: string): boolean {
  return ['download', 'import', 'comments', 'transcribe', 'ocr', 'index'].includes(step.kind)
    && (['failed', 'interrupted', 'blocked', 'cancelled', 'partial'].includes(step.status) || (step.kind === 'ocr' && step.status === 'awaiting_authorization'))
    && !['queued', 'running'].includes(taskStatus)
}

function canRetryModelStep(step: TaskStep, task: TaskRecord): boolean {
  return ['analyze_structure', 'knowledge_cards', 'generate_scripts'].includes(step.kind)
    && ['failed', 'interrupted', 'blocked', 'cancelled', 'partial'].includes(step.status)
    && !['queued', 'running'].includes(task.status)
    && !hasUnsuccessfulDependency(step, task)
}

function isLocalOcr(step: TaskStep): boolean {
  return step.kind === 'ocr' && !props.consents.some((consent) => consent.step_kind === 'ocr')
}

function canRetryAnalysis(step: TaskStep, taskStatus: string): boolean {
  return step.kind === 'analyze_comments'
    && step.error_code !== 'comments_analysis_stale'
    && ['failed', 'interrupted', 'blocked', 'cancelled', 'partial'].includes(step.status)
    && !['queued', 'running'].includes(taskStatus)
}

function canSkip(step: TaskStep, taskStatus: string): boolean {
  return ['queued', 'running', 'awaiting_authorization'].includes(taskStatus)
    && (step.status === 'queued' || (step.kind === 'ocr' && step.status === 'running'))
}

function elapsedLabel(startedAt: string | null): string {
  if (!startedAt) return '未知'
  const timestamp = Date.parse(startedAt)
  if (Number.isNaN(timestamp)) return '未知'
  const elapsed = Math.max(0, Math.floor((currentTime.value - timestamp) / 1000))
  const minutes = Math.floor(elapsed / 60)
  const seconds = elapsed % 60
  return minutes ? `${minutes} 分 ${seconds} 秒` : `${seconds} 秒`
}

function formatBytes(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '未知'
  if (value < 1024) return `${value} B`
  const units = ['KB', 'MB', 'GB', 'TB']
  let amount = value / 1024
  let unit = 0
  while (amount >= 1024 && unit < units.length - 1) { amount /= 1024; unit++ }
  return `${amount.toFixed(amount >= 100 ? 0 : 1)} ${units[unit]}`
}

function durationLabel(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return '未知'
  const seconds = Math.max(0, Math.floor(value))
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainingSeconds = seconds % 60
  return hours ? `${hours} 小时 ${minutes} 分` : minutes ? `${minutes} 分 ${remainingSeconds} 秒` : `${remainingSeconds} 秒`
}

function downloadQuietSeconds(step: TaskStep): number | null {
  if (step.kind !== 'download' || step.status !== 'running') return null
  const timestamp = Date.parse(step.last_progress_at ?? step.started_at ?? '')
  if (Number.isNaN(timestamp)) return null
  return Math.max(0, Math.floor((currentTime.value - timestamp) / 1000))
}

function isDownloadStalled(step: TaskStep): boolean {
  return (downloadQuietSeconds(step) ?? 0) >= 180
}

function canContinueFirstAnalysis(step: TaskStep): boolean {
  const consent = [...props.consents].reverse().find((item) => item.step_kind === 'analyze_comments')
  return step.kind === 'analyze_comments' && step.error_code === 'comments_analysis_stale'
    && !['queued', 'running'].includes(props.task.status)
    && Boolean(consent?.authorized && consent.artifact_ids.length === 0)
    && !props.modelRuns.some((run) => run.step_id === step.id)
    && Boolean(latestCommentNote(props.artifacts))
}

function canReconfigureComments(step: TaskStep, task: TaskRecord): boolean {
  const analysis = task.steps.find((candidate) => candidate.kind === 'analyze_comments')
  const idleCommentStatuses = ['completed', 'partial', 'failed', 'interrupted', 'blocked'].includes(step.status)
    || (step.status === 'queued' && ['queued', 'running'].includes(task.status))
  return step.kind === 'comments'
    && Boolean(props.commentState)
    && idleCommentStatuses
    && task.status !== 'cancelled'
    && (!analysis || analysis.status !== 'running'
      && (analysis.status !== 'queued' || step.status === 'queued'))
}

function commentSettingsChanged(): boolean {
  const state = props.commentState
  if (!state) return false
  return commentSortOrder.value !== state.sort_order
    || commentIncludeReplies.value !== state.include_replies
}

function commentScopeChanged(): boolean {
  const state = props.commentState
  if (!state) return false
  return commentIncludeReplies.value !== state.include_replies
}

function openCommentSettings(stepId: string): void {
  const state = props.commentState
  if (!state) return
  commentSettingsStepId.value = stepId
  commentSortOrder.value = state.sort_order
  commentIncludeReplies.value = state.include_replies
  commentReanalyze.value = false
  commentSettingsDialog.value?.showModal()
}

function closeCommentSettings(): void {
  if (commentSettingsDialog.value?.open) commentSettingsDialog.value.close()
}

function submitCommentSettings(): void {
  if (props.busy || !commentSettingsStepId.value || !commentSettingsChanged()) return
  emit('reconfigure-comments', commentSettingsStepId.value, {
    sort_order: commentSortOrder.value,
    include_replies: commentIncludeReplies.value,
    reanalyze_comments: commentReanalyze.value,
  })
  closeCommentSettings()
}

function retryAnalysis(stepId: string): void {
  retryApprovedStepId.value = ''
  emit('retry', stepId, undefined, false, undefined, false, props.textAiExecution === 'doubao_cli')
}

function retryModelStep(stepId: string): void {
  if (retryApprovedStepId.value !== stepId) return
  retryApprovedStepId.value = ''
  const step = props.task.steps.find((candidate) => candidate.id === stepId)
  const localTextAi = Boolean(step && isDoubaoTextAiStep(step))
  emit('retry', stepId, undefined, false, undefined,
    step?.kind === 'knowledge_cards' && localTextAi, localTextAi)
}

function analysisModel(consents: TaskConsentRecord[]): string {
  const consent = [...consents].reverse().find((item) => item.step_kind === 'analyze_comments' && item.authorized)
  return consent ? `${consent.provider_id} · ${consent.model_id}` : '原授权模型'
}

function retryAnalysisHelp(step: TaskStep): string {
  const messages: string[] = []
  if (step.kind === 'analyze_structure') {
    if (isDoubaoTextAiStep(step)) {
      messages.push('将使用豆包重新发送本步骤选择的转写与 OCR 文本；实际用量和费用未知。')
    } else {
      const consent = stepConsent(step)
      const model = consent ? `${consent.provider_id} · ${consent.model_id}` : '原授权模型'
      messages.push(`将使用 ${model} 重新发送本步骤选择的转写与 OCR 文本；费用取决于服务商。`)
    }
    return messages.join('\n\n')
  }
  if (step.status === 'partial') {
    messages.push('继续时会校验并复用已保存的批次响应，只处理尚未完成的部分。若某批次已有调用记录但缺少匹配的有效响应，会为避免重复调用而停止，不会自动重发；新发起的批次仍可能产生额外用量或费用。')
  }
  if (step.error_code === 'provider_timeout') {
    messages.push('本次请求结果未知，服务商可能已经处理或计费。请先查看模型调用记录；重新请求可能产生额外费用。')
  }
  if (isDoubaoTextAiStep(step)) {
    messages.push(step.status === 'partial'
      ? '未调用的评论批次将由豆包继续处理；实际用量和费用未知。'
      : '将使用豆包重新发送本步骤的评论资料；实际用量和费用未知。')
  } else {
    messages.push(step.status === 'partial'
      ? `未调用的评论批次将由 ${analysisModel(props.consents)} 继续处理；费用未知。`
      : `将使用 ${analysisModel(props.consents)} 重新发送本步骤的评论资料；费用未知。`)
  }
  return messages.join('\n\n')
}

function latestCommentNote(artifacts: TaskArtifact[]): TaskArtifact | undefined {
  return artifacts.filter((item) => item.kind === 'note' && item.metadata.scope === 'comments')
    .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.version - a.version || b.id.localeCompare(a.id))[0]
}

function authorizeComments(stepId: string, artifactId: string): void {
  if (!authorizeUpdatedComments.value) return
  authorizeUpdatedComments.value = false
  emit('reauthorize-comments', stepId, artifactId)
}
</script>

<template>
  <ol class="task-step-list">
    <li v-for="step in task.steps" :key="step.id" class="task-step-card">
      <details class="task-step-details">
        <summary class="task-step-summary">
          <span class="task-step-index">{{ step.ordinal + 1 }}</span>
          <span class="task-step-summary-content">
            <span class="task-step-name">{{ stepLabel(step) }}</span>
            <span v-if="stepMessage(step)" class="task-step-summary-message" :title="stepMessage(step) ?? ''">{{ stepMessage(step) }}</span>
            <span v-else class="task-step-summary-message">{{ step.status === 'queued' ? '等待前置步骤或可用资源' : '点击查看详情' }}</span>
          </span>
          <span class="status-badge" :class="cssStatus(step.status)">{{ stepStatusLabel(step, task) }}</span>
          <span class="task-step-expand" aria-hidden="true">⌄</span>
        </summary>
        <div class="task-step-content">
          <div v-if="step.status === 'running' && step.progress !== null" class="task-progress" :aria-label="`处理进度 ${Math.round(step.progress)}%`">
            <div class="task-progress-track"><span :style="{ width: `${Math.min(100, Math.max(0, step.progress))}%` }"></span></div>
            <span>{{ Math.round(step.progress) }}%</span>
          </div>
          <div v-else-if="step.status === 'running'" class="task-progress" role="status" aria-label="步骤正在处理">
            <div class="task-progress-track is-indeterminate"><span></span></div>
            <span>处理中</span>
          </div>

          <div v-if="step.kind === 'download' && step.status === 'running'" class="download-transfer-status">
            <p v-if="step.downloaded_bytes != null" class="helper">
              已下载 {{ formatBytes(step.downloaded_bytes) }}<template v-if="step.total_bytes != null"> / {{ formatBytes(step.total_bytes) }}</template>
              · {{ step.speed_bytes_per_second == null ? '速度计算中' : `${formatBytes(step.speed_bytes_per_second)}/秒` }}
              · 预计剩余 {{ durationLabel(step.eta_seconds) }}
            </p>
            <p v-else class="helper">正在获取视频流，尚未收到媒体数据。</p>
            <p class="helper">最近收到数据：{{ step.last_progress_at ? `${elapsedLabel(step.last_progress_at)}前` : '尚无数据' }}；自动重试 {{ step.automatic_retry_count ?? 0 }}/2。</p>
            <p v-if="isDownloadStalled(step)" class="task-step-message task-step-error">
              <template v-if="step.automatic_retry_count">已连续 3 分钟没有新增媒体数据；系统已开始第 {{ step.automatic_retry_count }} 次自动恢复，正在重新解析并尝试续传。若仍未恢复，可用页面顶部“取消任务”停止，再选择普通重试或 720p 重试。</template>
              <template v-else>已连续 3 分钟没有新增媒体数据。系统会在当前连接超时后刷新视频地址并自动重试，最多 2 次；如仍未恢复，可用页面顶部“取消任务”停止，再选择普通重试或 720p 重试。</template>
              已下载的临时分片会保留。
            </p>
            <p v-else class="helper">若连续 3 分钟没有新增数据，系统会在连接超时后尝试自动恢复；也可用页面顶部“取消任务”安全停止。</p>
          </div>

          <p v-if="stepMessage(step)" class="task-step-message" :class="{ 'task-step-error': Boolean(step.error_code) }">{{ stepMessage(step) }}</p>
          <p v-if="step.kind === 'download' && step.status !== 'running' && step.downloaded_bytes != null" class="helper">
            上次传输到 {{ formatBytes(step.downloaded_bytes) }}<template v-if="step.total_bytes != null"> / {{ formatBytes(step.total_bytes) }}</template> 时停止；自动重试 {{ step.automatic_retry_count ?? 0 }} 次，临时分片已保留。
          </p>
          <p v-if="step.kind === 'analyze_comments' && step.status === 'running'" class="helper">取消不能立即中断当前云端请求；单次连接或读取等待上限为 10 分钟，并非整个步骤的总耗时上限。</p>
          <p v-if="step.kind === 'comments' && commentState?.stop_reason && (step.status === 'partial' || commentState.stop_reason.includes('楼中楼'))" class="task-step-message">已保存 {{ commentState.collected_count }} 条，{{ commentState.page_count }} 页。{{ step.status === 'partial' ? '停止原因' : '采集提示' }}：{{ commentState.stop_reason }}</p>
          <div v-if="canReconfigureComments(step, task)" class="task-step-actions comment-settings-action">
            <p>可调整评论排序或是否采集楼中楼；任务其他步骤会继续执行。</p>
            <button class="button button-secondary button-small" type="button" :disabled="busy" @click="openCommentSettings(step.id)">调整评论设置并再次处理</button>
          </div>
          <dl class="task-step-artifacts">
            <div><dt>前置步骤</dt><dd>{{ dependencyNames(step.depends_on, task) }}</dd></div>
            <div v-if="inputArtifactIds(step).length"><dt>输入产物</dt><dd>{{ artifactNames(inputArtifactIds(step), artifacts) }}</dd></div>
            <div><dt>输出产物</dt><dd>{{ outputArtifactNames(step, step.output_artifact_ids, artifacts) }}</dd></div>
            <div><dt>重试次数</dt><dd>{{ step.retry_count }}</dd></div>
          </dl>

          <div v-if="step.kind === 'ocr' && step.status === 'running'" class="task-step-actions">
            <p v-if="step.message?.startsWith('本地 OCR')">跳过会在当前画面处理完成后停止 OCR，其他步骤继续；顶部“取消任务”会停止整条任务。</p>
            <p v-else-if="step.message?.startsWith('云端 OCR 正在批量识别')">云端请求已耗时 {{ elapsedLabel(step.started_at) }}。请求发出后无法撤回；跳过会在当前请求返回后生效，服务商可能仍会计费。顶部“取消任务”会停止整条任务。</p>
            <p v-else>云端请求尚未发出；跳过会在本机关键帧准备结束后生效，后续步骤继续。顶部“取消任务”会停止整条任务。</p>
          </div>

          <div v-if="canSkip(step, task.status)" class="task-step-actions">
            <p v-if="step.status === 'queued'">跳过后，依赖此步骤且仍在排队的步骤也会一并跳过。</p>
            <button class="button button-secondary button-small" type="button" :disabled="busy || step.error_code === 'step_skip_requested'" @click="emit('skip', step.id)">
              {{ step.error_code === 'step_skip_requested' ? '正在停止…' : busy ? '正在提交…' : '跳过此步骤' }}
            </button>
          </div>

          <div v-if="isLocalOcr(step) && canRetry(step, task.status)" class="task-step-actions">
            <p>继续会复用已保存的识别画面；没有可用记录时从第一张开始。重新开始会清除已保存记录。</p>
            <div class="button-row">
              <button class="button button-small" type="button" :disabled="busy" @click="emit('retry', step.id, 'continue')">
                {{ busy ? '正在提交…' : '继续' }}
              </button>
              <button class="button button-secondary button-small" type="button" :disabled="busy" @click="emit('retry', step.id, 'restart')">
                重新开始
              </button>
            </div>
          </div>
          <div v-if="step.kind === 'transcribe' && canRetry(step, task.status)" class="task-step-actions">
            <TranscriptionRetrySettings
              :task-id="task.id"
              :step-id="step.id"
              :config="transcriptionConfig"
              :busy="busy"
              @retry="(stepId, transcriptionAuthorized) => emit('retry', stepId, undefined, transcriptionAuthorized)"
            />
          </div>
          <div v-else-if="canRetry(step, task.status) && step.kind === 'download' && task.source.platform === 'youtube'" class="task-step-actions">
            <p>普通重试会尝试续传已有临时文件；若原画质持续失败，可改用最高 720p 下载，原画质的临时文件会保留。</p>
            <div class="button-row">
              <button class="button button-secondary button-small" type="button" :disabled="busy" @click="emit('retry', step.id)">
                {{ busy ? '正在提交…' : '普通重试' }}
              </button>
              <button class="button button-small" type="button" :disabled="busy" @click="emit('retry', step.id, undefined, false, '720p')">
                {{ busy ? '正在提交…' : '改用 720p 重试' }}
              </button>
            </div>
          </div>
          <div v-else-if="canRetry(step, task.status) && !isLocalOcr(step)" class="task-step-actions">
            <button class="button button-secondary button-small" type="button" :disabled="busy" @click="emit('retry', step.id)">
              {{ busy ? '正在提交…' : step.kind === 'ocr' && step.status === 'awaiting_authorization' ? '继续识别' : step.kind === 'import' && step.status === 'interrupted' ? '继续本地导入' : '重试此步骤' }}
            </button>
          </div>
          <div v-if="canRetryModelStep(step, task)" class="task-step-actions">
            <p v-if="isDoubaoTextAiStep(step) && step.kind === 'analyze_structure'">将使用豆包重新发送本步骤选择的转写与 OCR 文本；实际用量和费用未知，已有分析产物会保留。</p>
            <p v-else-if="isDoubaoTextAiStep(step)">会先复用与当前输入和豆包版本相符的已保存响应；没有可用响应时会按本步骤重新发送评论、口播正文或风格资料。费用和 Token 用量未知；已保存的分析结果和稿件会保留。</p>
            <p v-else-if="step.kind === 'knowledge_cards'">会先复用与当前口播稿、提示词和模型相符的已保存响应；没有可用响应时才请求模型，可能产生费用。中断前已保存的卡片会保留。</p>
            <p v-else-if="step.kind === 'analyze_structure'">将使用已保存的转写和画面文字重新调用当前文本模型，可能产生费用；已有分析产物会保留。</p>
            <p v-else>将按原任务选择的文案风格重新调用当前文本模型，可能产生费用；已有口播稿会保留。</p>
            <label class="consent-check"><input type="checkbox" :checked="retryApprovedStepId === step.id" :disabled="busy" @change="retryApprovedStepId = ($event.target as HTMLInputElement).checked ? step.id : ''" /> {{ isDoubaoTextAiStep(step) ? '我确认允许豆包在没有可复用结果时重新处理本步骤材料。' : step.kind === 'knowledge_cards' ? '我已了解没有可复用响应时会重新调用云端模型，并可能产生额外费用。' : '我已了解本次重试会重新调用云端模型，并可能产生额外费用。' }}</label>
            <button class="button button-secondary button-small" type="button" :disabled="busy || retryApprovedStepId !== step.id" @click="retryModelStep(step.id)">
              {{ busy ? '正在提交…' : step.kind === 'knowledge_cards' ? '确认并重新生成知识卡' : step.kind === 'analyze_structure' ? '确认并重新分析内容结构' : '确认并重新生成口播稿' }}
            </button>
          </div>
          <div v-if="canRetryAnalysis(step, task.status)" class="task-step-actions">
            <div class="task-step-retry-row">
              <button class="button button-secondary button-small" type="button" :disabled="busy" @click="retryAnalysis(step.id)">{{ busy ? '正在提交…' : step.status === 'partial' ? '继续筛选评论' : '重试筛选评论' }}</button>
              <ElTooltip :content="retryAnalysisHelp(step)" effect="light" :trigger="['hover', 'focus']" placement="top" :show-after="250" popper-class="task-step-retry-tooltip">
                <span class="task-step-info" tabindex="0" aria-label="查看继续筛选说明">?</span>
              </ElTooltip>
              <button v-if="modelRuns.some((run) => run.step_id === step.id)" class="text-button task-step-model-runs-link" type="button" @click="emit('view-model-runs')">查看模型调用记录</button>
            </div>
          </div>
          <div v-if="canContinueFirstAnalysis(step)" class="task-step-actions">
            <p v-if="isDoubaoTextAiStep(step)">尚未发送评论；豆包将筛选已保存的评论，实际用量和费用未知。</p>
            <p v-else>尚未发送评论；将使用创建任务时已授权的模型筛选已保存的评论。</p>
            <label v-if="isDoubaoTextAiStep(step)" class="consent-check"><input type="checkbox" :checked="retryApprovedStepId === step.id" :disabled="busy" @change="retryApprovedStepId = ($event.target as HTMLInputElement).checked ? step.id : ''" /> 我确认将评论资料发送给豆包。</label>
            <button class="button button-secondary button-small" type="button" :disabled="busy || (isDoubaoTextAiStep(step) && retryApprovedStepId !== step.id)" @click="isDoubaoTextAiStep(step) ? retryAnalysis(step.id) : emit('retry', step.id)">继续筛选已采集评论</button>
          </div>
          <div v-else-if="step.kind === 'analyze_comments' && step.error_code === 'comments_analysis_stale' && !['queued', 'running'].includes(task.status) && latestCommentNote(artifacts)" class="task-step-actions">
            <p>评论资料可能不完整或已经更新：{{ latestCommentNote(artifacts)?.name }}（{{ latestCommentNote(artifacts)?.id }}）。将发送给本机当前配置的文本模型，费用未知。</p>
            <label><input v-model="authorizeUpdatedComments" type="checkbox" :disabled="busy" /> 我已了解评论可能不完整，同意发送当前评论并分析</label>
            <button class="button button-secondary button-small" type="button" :disabled="busy || !authorizeUpdatedComments" @click="authorizeComments(step.id, latestCommentNote(artifacts)!.id)">重新授权并分析评论</button>
          </div>
        </div>
      </details>
    </li>
  </ol>
  <dialog ref="commentSettingsDialog" class="comment-reconfigure-dialog" aria-labelledby="comment-settings-title" @click.self="closeCommentSettings()" @cancel.prevent="closeCommentSettings()">
    <form class="comment-reconfigure-form" @submit.prevent="submitCommentSettings()">
      <div class="comment-reconfigure-head">
        <div>
          <h2 id="comment-settings-title">调整公开评论采集设置</h2>
          <p>只重新处理评论相关步骤；视频下载、转写和 OCR 结果会保留。</p>
        </div>
        <button class="text-button comment-dialog-close" type="button" aria-label="关闭" @click="closeCommentSettings()">×</button>
      </div>
      <label class="comment-setting-field">
        <span>评论排序</span>
        <select v-model="commentSortOrder" class="select-control">
          <option value="likes_desc">按点赞数从高到低</option>
          <option value="time_desc">按发布时间从新到旧</option>
          <option value="time_asc">按发布时间从旧到新</option>
        </select>
      </label>
      <label class="comment-setting-toggle">
        <input v-model="commentIncludeReplies" type="checkbox" />
        <span>同时采集楼中楼回复</span>
      </label>
      <div class="comment-reconfigure-note" role="status">
        <template v-if="commentScopeChanged()">采集范围变化后，会按新范围重新采集评论并更新当前任务的评论列表。历史评论资料文件和已生成分析会保留。</template>
        <template v-else>仅修改排序时，会直接按已保存的评论重新生成资料，不会再次请求平台。</template>
      </div>
      <div v-if="task.steps.some((step) => step.kind === 'analyze_comments')" class="comment-reanalyze-block">
        <label class="comment-setting-toggle">
          <input v-model="commentReanalyze" type="checkbox" />
          <span>评论更新后，自动重新筛选</span>
        </label>
        <p v-if="commentReanalyze" class="comment-reanalyze-warning">
          <template v-if="textAiExecution === 'doubao_cli'">将把更新后的评论资料发送给豆包；实际用量和费用未知。</template>
          <template v-else>将把更新后的评论资料发送给原任务的云端文本模型，可能产生费用。</template>
        </p>
        <p v-else class="comment-reanalyze-warning">未勾选时只更新评论资料；筛选步骤会等待你之后确认是否重新分析。</p>
      </div>
      <div class="comment-reconfigure-actions">
        <button class="button button-secondary button-small" type="button" @click="closeCommentSettings()">取消</button>
        <button class="button button-small" type="submit" :disabled="busy || !commentSettingsChanged()">
          {{ commentScopeChanged() ? '保存并重新采集评论' : '保存设置并更新资料' }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.comment-settings-action { padding-top: 10px; border-top: 1px solid var(--line); }
.comment-reconfigure-dialog { width: min(520px, calc(100vw - 28px)); max-height: min(86dvh, 680px); padding: 0; overflow: auto; border: 1px solid var(--line); border-radius: 10px; background: var(--paper); color: var(--ink); box-shadow: 0 18px 56px rgba(31, 35, 41, .2); }
.comment-reconfigure-dialog::backdrop { background: rgba(31, 35, 41, .38); }
.comment-reconfigure-form { display: grid; gap: 18px; padding: 22px; }
.comment-reconfigure-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; }
.comment-reconfigure-head h2 { margin: 0; font-size: 18px; line-height: 1.4; }
.comment-reconfigure-head p, .comment-reanalyze-warning { margin: 5px 0 0; color: var(--muted); font-size: 12px; line-height: 1.6; }
.comment-dialog-close { min-width: 30px; font-size: 22px; line-height: 1; }
.comment-setting-field { display: grid; gap: 7px; color: var(--ink); font-size: 13px; font-weight: 600; }
.comment-setting-field select { width: 100%; min-height: 38px; padding: 0 10px; font-size: 13px; }
.comment-setting-toggle { display: flex; align-items: flex-start; gap: 9px; color: var(--ink); font-size: 13px; line-height: 1.55; cursor: pointer; }
.comment-setting-toggle input { margin: 3px 0 0; accent-color: var(--pine); }
.comment-reconfigure-note { padding: 11px 12px; border: 1px solid var(--accent-line); border-radius: 7px; background: var(--pine-soft); color: var(--muted); font-size: 12px; line-height: 1.6; }
.comment-reanalyze-block { display: grid; gap: 5px; padding-top: 14px; border-top: 1px solid var(--line); }
.comment-reconfigure-actions { display: flex; justify-content: flex-end; gap: 9px; padding-top: 4px; }
@media (max-width: 560px) {
  .comment-reconfigure-form { gap: 15px; padding: 17px; }
  .comment-reconfigure-head h2 { font-size: 16px; }
  .comment-reconfigure-actions { flex-wrap: wrap; }
}
</style>
