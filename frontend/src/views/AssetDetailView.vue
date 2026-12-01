<script setup lang="ts">
import { computed, nextTick, onActivated, onBeforeUnmount, onDeactivated, ref, watch } from 'vue'
import { ElDialog } from 'element-plus'
import 'element-plus/es/components/dialog/style/css'
import { RouterLink, useRoute, useRouter } from 'vue-router'
import { ApiError, api } from '../api/client'
import type { CommentAnalysisOptions, CommentCollectionState, ObsidianOutputDirectory, TaskArtifact, TaskDetail, TaskStep, TranscriptComparisonData, VaultPreview } from '../api/types'
import ArtifactViewer from '../components/ArtifactViewer.vue'
import TaskSteps from '../components/TaskSteps.vue'
import CommentList from '../components/CommentList.vue'
import CommentInsights from '../components/CommentInsights.vue'
import ScriptEditor from '../components/ScriptEditor.vue'
import KnowledgeCardReview from '../components/KnowledgeCardReview.vue'
import StructureAnalysis from '../components/StructureAnalysis.vue'
import MarkdownTextEditor from '../components/MarkdownTextEditor.vue'
import MarkdownPreview from '../components/MarkdownPreview.vue'
import VaultLibraryDialog from '../components/VaultLibraryDialog.vue'

const route = useRoute()
const router = useRouter()
type DetailTab = 'files' | 'proof' | 'comments' | 'scripts' | 'knowledge'
const detailTabs: Array<{ id: DetailTab; label: string }> = [
  { id: 'files', label: '产物' },
  { id: 'proof', label: '转写与校对' },
  { id: 'comments', label: '评论' },
  { id: 'scripts', label: '稿件' },
  { id: 'knowledge', label: '知识卡' },
]
const taskId = computed(() => typeof route.params.taskId === 'string' ? route.params.taskId : '')
const detail = ref<TaskDetail | null>(null)
const taskDurationNow = ref(Date.now())
const stepDetailsExpanded = ref(false)
const modelRunDisclosure = ref<HTMLDetailsElement | null>(null)
const titleExpanded = ref(false)
const descriptionExpanded = ref(false)
const activeDetailTab = ref<DetailTab>('files')
const commentState = ref<CommentCollectionState | null>(null)
const commentArtifact = computed(() => (detail.value?.artifacts ?? []).filter(item => item.kind === 'note' && item.metadata.scope === 'comments').sort((a, b) => b.created_at.localeCompare(a.created_at) || b.version - a.version)[0])
const collectedCommentCount = computed(() => {
  const value = commentArtifact.value?.metadata.collected_count
  return typeof value === 'number' && Number.isFinite(value) ? value : (commentState.value?.collected_count ?? 0)
})
const commentAnalysisStep = computed(() => [...(detail.value?.task.steps ?? [])].reverse().find(step => step.kind === 'analyze_comments'))
const hasCommentAnalysis = computed(() => (detail.value?.artifacts ?? []).some(item => item.kind === 'comment_analysis_json'))
const commentAnalysisRevision = computed(() => (detail.value?.artifacts ?? []).filter(item => item.kind === 'comment_analysis_json').sort((a, b) => b.created_at.localeCompare(a.created_at) || b.version - a.version)[0]?.id ?? '')
const modelRunGroups = computed(() => {
  const groups = new Map<string, { id: string; label: string; step: TaskStep | null; runs: TaskDetail['model_runs'] }>()
  const steps = new Map((detail.value?.task.steps ?? []).map(step => [step.id, step]))
  for (const run of detail.value?.model_runs ?? []) {
    const key = run.step_id ?? 'unassigned'
    let group = groups.get(key)
    if (!group) {
      const step = run.step_id ? steps.get(run.step_id) ?? null : null
      group = { id: key, label: step ? stepLabels[step.kind] ?? step.kind : modelRunOperationLabel(run), step, runs: [] }
      groups.set(key, group)
    }
    group.runs.push(run)
  }
  return [...groups.values()]
})
const modelRunOverview = computed(() => {
  const runs = detail.value?.model_runs ?? []
  const outcomes = modelRunOutcomeSummary(runs)
  return [`${runs.length} 次调用`, outcomes].filter(Boolean).join(' · ')
})
const commentSourceUrl = computed(() => {
  const asset = detail.value?.asset
  if (asset?.platform === 'douyin' && /^\d{1,30}$/.test(asset.source_id ?? '')) return 'https://www.douyin.com/video/' + asset.source_id
  if (asset?.platform === 'bilibili' && /^BV[0-9A-Za-z]{10}$/.test(asset.source_id ?? '')) return 'https://www.bilibili.com/video/' + asset.source_id
  return ''
})
const originalVideoUrl = computed(() => {
  const source = detail.value?.task.source
  if (source?.kind !== 'url') return ''
  try {
    const url = new URL(source.value)
    return ['http:', 'https:'].includes(url.protocol) ? url.href : ''
  } catch {
    return ''
  }
})
const loading = ref(false)
const actionBusy = ref(false)
const error = ref('')
const actionError = ref('')
const articleGenerationBusyId = ref('')
const articleGenerationError = ref('')
const editableArtifactId = ref('')
const loadedTextArtifactId = ref('')
const editedText = ref('')
const editExpectedSha256 = ref('')
const reviewCopySuffix = ref('')
const textPreviewBusy = ref(false)
const textSaveBusy = ref(false)
const textSaveMessage = ref('')
const textEditSnapshot = ref('')
const textCopyMessage = ref('')
const transcriptReconcileBusy = ref(false)
const transcriptReconcileMessage = ref('')
const transcriptComparison = ref<TranscriptComparisonData | null>(null)
const transcriptComparisonBusy = ref(false)
const transcriptComparisonOpen = ref(false)
const transcriptComparisonMessage = ref('')
const transcriptUndoMessage = ref('')
const fullOcrEvidenceBusy = ref(false)
const fullOcrEvidenceContent = ref('')
const fullOcrEvidenceMessage = ref('')
const taskFolderBusy = ref(false)
const taskFolderMessage = ref('')
const selectedReviewedTranscriptId = ref('')
const selectedCommentIds = ref<string[]>([])
const commentBrowserRefreshKey = ref(0)
const videoNotesBusy = ref(false)
const videoNotesMessage = ref('')
const selectedVaultArtifact = ref('')
const vaultTargetPath = ref('')
const vaultPreview = ref<VaultPreview | null>(null)
const vaultBusy = ref(false)
const vaultMessage = ref('')
const vaultLibraries = ref<ObsidianOutputDirectory[]>([])
const vaultLibraryName = ref('')
const proofViewMode = ref<'preview' | 'edit'>('preview')
const vaultImportBusy = ref(false)
const vaultImportMessage = ref('')
const vaultImportDialogOpen = ref(false)
const vaultImportLibraries = ref<ObsidianOutputDirectory[]>([])
let vaultImportLibraryResolve: ((name: string | null) => void) | null = null
const scriptEditor = ref<InstanceType<typeof ScriptEditor> | null>(null)
const scriptRegenerationTarget = ref<HTMLElement | null>(null)
const knowledgeEditor = ref<InstanceType<typeof KnowledgeCardReview> | null>(null)
let pollTimer: ReturnType<typeof setTimeout> | undefined
let taskDurationTimer: ReturnType<typeof setInterval> | undefined
let requestSequence = 0
let textPreviewSequence = 0
let transcriptComparisonSequence = 0
let tabActive = true
let autoOpenedQueryArtifactId = ''

const taskActive = computed(() => ['queued', 'running', 'awaiting_authorization'].includes(detail.value?.task.status ?? ''))
const canCancel = computed(() => ['queued', 'running', 'interrupted', 'awaiting_authorization'].includes(detail.value?.task.status ?? ''))
const displayTitle = computed(() => detail.value?.asset.title || detail.value?.asset.source_id || '未命名素材')
const displayDescription = computed(() => detail.value?.asset.description?.trim() || '')
const titleCanExpand = computed(() => displayTitle.value.length > 80)
const descriptionCanExpand = computed(() => displayDescription.value.length > 180)
const videoMetadata = computed(() => {
  const artifacts = detail.value?.artifacts ?? []
  for (let index = artifacts.length - 1; index >= 0; index -= 1) {
    if (artifacts[index].kind === 'video') return artifacts[index].metadata
  }
  return {}
})
const videoAuthor = computed(() => detail.value?.asset.author?.trim() || videoMetadataText('author') || '未获取')
const videoPublishedAt = computed(() => formatDate(detail.value?.asset.published_at || videoMetadataText('published_at')))
const videoDuration = computed(() => formatDuration(videoMetadata.value.duration_seconds))
const videoResolution = computed(() => {
  const { width, height } = videoMetadata.value
  return typeof width === 'number' && width > 0 && typeof height === 'number' && height > 0
    ? `${width} × ${height}`
    : '未获取'
})
const stepLabels: Record<string, string> = {
  download: '下载视频与封面', import: '导入本地媒体', transcribe: '语音转文字', ocr: '字幕 OCR',
  comments: '采集公开评论', analyze_comments: '筛选评论', analyze_structure: '拆解内容结构',
  knowledge_cards: '生成知识卡', generate_scripts: '生成口播稿', index: '建立本地索引',
  write_obsidian: '写入知识库',
}
const activeSteps = computed(() => detail.value?.task.steps.filter((step) => step.status === 'running') ?? [])
const finalizedScriptArtifacts = computed(() => (detail.value?.artifacts ?? []).filter((artifact) => artifact.kind === 'final_script' && artifact.metadata.finalized === true && artifact.metadata.human_reviewed === true))
const activeStep = computed(() => activeSteps.value[0] ?? null)
const activeOcrStep = computed(() => activeSteps.value.find((step) => step.kind === 'ocr') ?? null)
function elapsedLabel(startedAt: string | null | undefined): string {
  if (!startedAt) return '未知'
  const timestamp = Date.parse(startedAt)
  if (Number.isNaN(timestamp)) return '未知'
  const elapsed = Math.max(0, Math.floor((Date.now() - timestamp) / 1000))
  const minutes = Math.floor(elapsed / 60)
  const seconds = elapsed % 60
  return minutes ? `${minutes} 分 ${seconds} 秒` : `${seconds} 秒`
}
function formatTaskDuration(totalSeconds: number): string {
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours) return `${hours} 小时 ${minutes} 分 ${seconds} 秒`
  if (minutes) return `${minutes} 分 ${seconds} 秒`
  return `${seconds} 秒`
}
const mainWorkflowDurationLabel = computed(() => {
  const timing = detail.value?.main_workflow_timing
  if (!timing) return ''
  if (timing.elapsed_seconds !== null) return formatTaskDuration(timing.elapsed_seconds)
  const startedAt = Date.parse(timing.running_since ?? '')
  if (!Number.isFinite(startedAt)) return ''
  return formatTaskDuration(Math.max(0, Math.floor((taskDurationNow.value - startedAt) / 1000)))
})
const taskProgressHelp = computed(() => {
  const message = activeOcrStep.value?.message ?? ''
  if (message.startsWith('本地 OCR 已处理') || message.startsWith('本地 OCR 已恢复')) return '本地 OCR 会按已完成画面的平均速度动态估算总用时和剩余时间。'
  if (message.startsWith('本地 OCR')) return '本地 OCR 正在准备；处理首张画面后会显示耗时估算。'
  if (message.startsWith('云端 OCR 正在批量识别')) return `云端 OCR 已耗时 ${elapsedLabel(activeOcrStep.value?.started_at)}；服务商不返回逐张进度，无法可靠估算剩余时间。`
  if (message.startsWith('云端 OCR')) return '云端 OCR 正在准备关键帧；开始批量请求后会显示已耗时。'
  return '页面每 2 秒同步一次状态；素材大小和平台响应会影响处理时长。'
})
const failedStep = computed(() => detail.value?.task.steps.find((step) => ['failed', 'blocked'].includes(step.status)) ?? null)
const completedStepCount = computed(() => detail.value?.task.steps.filter((step) => step.status === 'completed').length ?? 0)
const partialStepCount = computed(() => detail.value?.task.steps.filter((step) => step.status === 'partial').length ?? 0)
const skippedStepCount = computed(() => detail.value?.task.steps.filter((step) => step.status === 'skipped').length ?? 0)
const taskProgressPercent = computed(() => {
  const steps = detail.value?.task.steps ?? []
  if (!steps.length) return 0
  if (detail.value?.task.status === 'completed') return 100
  const currentFraction = activeSteps.value.reduce((total, step) => total + (typeof step.progress === 'number' ? Math.min(100, Math.max(0, step.progress)) / 100 : 0), 0)
  return Math.round(((completedStepCount.value + skippedStepCount.value + currentFraction) / steps.length) * 100)
})
function progressSegmentPercent(step: TaskStep): number {
  if (['completed', 'partial', 'skipped'].includes(step.status)) return 100
  if (step.status === 'running' && typeof step.progress === 'number') return Math.min(100, Math.max(0, step.progress))
  return 0
}
function progressSegmentClass(step: TaskStep): Record<string, boolean> {
  return {
    'is-running': step.status === 'running',
    'is-indeterminate': step.status === 'running' && step.progress == null,
    'is-attention': ['failed', 'blocked'].includes(step.status),
    'is-partial': step.status === 'partial',
    'is-skipped': step.status === 'skipped',
  }
}
const progressIndeterminate = computed(() => {
  const status = detail.value?.task.status
  return status === 'queued' || (status === 'running' && (!activeSteps.value.length || activeSteps.value.some((step) => step.progress == null)))
})
const liveProgressMessage = computed(() => {
  const task = detail.value?.task
  if (!task) return ''
  if (task.status === 'queued') return '任务已进入本机队列，等待开始。'
  if (task.status === 'awaiting_authorization') return '此前暂停的 OCR 步骤可以直接继续识别。'
  if (task.status === 'running') {
    if (activeSteps.value.length > 1) return `正在并行处理：${activeSteps.value.map((step) => stepLabels[step.kind] ?? step.kind).join('、')}。`
    const step = activeStep.value
    if (!step) return '任务正在执行。'
    const label = stepLabels[step.kind] ?? step.kind
    return step.message ? `正在${label}：${step.message}` : `正在${label}。`
  }
  if (task.status === 'failed' || task.status === 'blocked') {
    const failed = failedStep.value
    const label = failed ? stepLabels[failed.kind] ?? failed.kind : '处理步骤'
    const reason = failed?.message ? `：${failed.message}` : '，请查看步骤说明。'
    return `任务${task.status === 'failed' ? '失败' : '受阻'}：${label}${reason}`
  }
  if (task.status === 'interrupted') return '任务已中断，尚未完成的步骤没有继续执行。'
  if (task.status === 'cancelled') return '任务已取消，尚未完成的步骤没有继续执行。'
  if (task.status === 'partial') return '任务部分完成；请检查步骤状态与停止原因。'
  if (task.status === 'completed') return skippedStepCount.value
    ? `任务已完成，跳过了 ${skippedStepCount.value} 个尚未开始的步骤。`
    : '本次选择的处理步骤已全部完成。'
  return '任务状态已更新。'
})
const taskNeedsAttention = computed(() => ['failed', 'blocked', 'interrupted', 'cancelled', 'partial'].includes(detail.value?.task.status ?? ''))
const vaultArtifacts = computed(() => (detail.value?.artifacts ?? []).filter((artifact) => artifact.kind === 'final_script'))
const pendingOcrStep = computed(() => detail.value?.task.steps.find((step) => step.kind === 'ocr' && step.status === 'awaiting_authorization') ?? null)
const currentStep = computed(() => activeStep.value
  ?? pendingOcrStep.value
  ?? failedStep.value
  ?? detail.value?.task.steps.find((step) => ['queued', 'pending'].includes(step.status))
  ?? null)
const currentStepLabel = computed(() => activeSteps.value.length > 1
  ? `${activeSteps.value.map((step) => stepLabels[step.kind] ?? step.kind).join('、')} · 并行处理中`
  : currentStep.value
  ? `${stepLabels[currentStep.value.kind] ?? currentStep.value.kind} · ${currentStep.value.status === 'running' ? '处理中' : currentStep.value.status === 'awaiting_authorization' ? '等待继续' : currentStep.value.status === 'failed' || currentStep.value.status === 'blocked' ? '需要处理' : '等待中'}`
  : detail.value?.task.status === 'completed' ? '所有步骤已完成' : '暂无运行步骤')
const canOpenTaskFolder = computed(() => Boolean(detail.value?.asset.archive_relative_path
  || detail.value?.artifacts.some((artifact) => artifact.relative_path)))
const editableTextArtifacts = computed(() => (detail.value?.artifacts ?? [])
  .filter((artifact) => ['transcript', 'transcript_draft', 'transcript_revision', 'ocr_result', 'ocr_revision'].includes(artifact.kind))
  .sort((left, right) => left.created_at.localeCompare(right.created_at) || left.id.localeCompare(right.id)))
const proofingTextOptions = computed(() => {
  const artifacts = editableTextArtifacts.value
  const newest = (items: TaskArtifact[]) => [...items]
    .sort((left, right) => right.created_at.localeCompare(left.created_at) || right.id.localeCompare(left.id))[0]
  const curated = [
    newest(artifacts.filter((artifact) => artifact.kind === 'transcript_revision' && artifact.metadata.human_edited === true)),
    newest(artifacts.filter((artifact) => artifact.kind === 'transcript_draft')),
    newest(artifacts.filter((artifact) => artifact.kind === 'transcript')),
  ].filter((artifact): artifact is TaskArtifact => Boolean(artifact))
  return curated.length ? curated : [newest(artifacts.filter((artifact) => ['ocr_result', 'ocr_revision'].includes(artifact.kind)))].filter((artifact): artifact is TaskArtifact => Boolean(artifact))
})
const scriptTranscriptSource = computed(() => editableTextArtifacts.value
  .filter((artifact) => ['transcript_revision', 'transcript_draft', 'transcript'].includes(artifact.kind))
  .sort((left, right) => {
    const leftReviewed = left.metadata.review_copy === true && left.metadata.human_edited === true
    const rightReviewed = right.metadata.review_copy === true && right.metadata.human_edited === true
    return Number(rightReviewed) - Number(leftReviewed) || right.created_at.localeCompare(left.created_at)
  })[0] ?? null)
const canRegenerateScripts = computed(() => {
  const task = detail.value?.task
  return Boolean(task
    && ['completed', 'partial'].includes(task.status)
    && task.steps.length > 0
    && task.steps.every((step) => ['completed', 'partial'].includes(step.status)))
})
const scriptRegenerationUnavailableReason = computed(() => {
  const task = detail.value?.task
  if (!task) return '正在读取任务状态。'
  if (taskActive.value) return '任务执行中；完成后可选择风格模板并重新生成。'
  if (!['completed', 'partial'].includes(task.status)) return '任务尚未结束，暂不能重新生成。'
  if (task.steps.some((step) => !['completed', 'partial'].includes(step.status))) return '仍有步骤未完成；请先处理完当前任务。'
  return ''
})
const hasTranscriptReconcileSources = computed(() => {
  const artifacts = detail.value?.artifacts ?? []
  const mediaArtifacts = artifacts
    .filter((artifact) => ['video', 'media'].includes(artifact.kind))
    .sort((left, right) => left.created_at.localeCompare(right.created_at) || left.id.localeCompare(right.id))
  const media = mediaArtifacts[mediaArtifacts.length - 1]
  if (!media) return false
  return ['transcript_raw', 'ocr_raw'].every((kind) => artifacts.some((artifact) =>
    artifact.kind === kind && artifact.metadata.source_artifact_id === media.id))
})
const canReconcileTranscript = computed(() => Boolean(
  detail.value
  && hasTranscriptReconcileSources.value
  && !['queued', 'running'].includes(detail.value.task.status)
  && !detail.value.task.steps.some((step) => ['queued', 'running'].includes(step.status)),
))
const transcriptReconcileUnavailableReason = computed(() => {
  if (!detail.value) return '正在载入任务资料。'
  if (!hasTranscriptReconcileSources.value) return '需先完成本任务的语音转写和 OCR 识别。'
  if (!canReconcileTranscript.value) return '请等待当前任务步骤结束后再重新校对。'
  return ''
})
const reviewedTranscriptArtifacts = computed(() => editableTextArtifacts.value
  .filter((artifact) => artifact.kind === 'transcript_revision' && artifact.metadata.review_copy === true && artifact.metadata.human_edited === true))
const selectedEditableTextArtifact = computed(() => editableTextArtifacts.value.find((artifact) => artifact.id === editableArtifactId.value) ?? null)
const reviewCopyEditorActive = computed(() => selectedEditableTextArtifact.value?.kind === 'transcript_draft'
  || selectedEditableTextArtifact.value?.metadata.review_copy === true)
const selectedVaultNotePath = computed(() => {
  const value = selectedEditableTextArtifact.value?.metadata.vault_note_path
  return typeof value === 'string' && value.trim() ? value.trim() : ''
})
const selectedVaultLibraryName = computed(() => {
  const value = selectedEditableTextArtifact.value?.metadata.vault_library_name
  return typeof value === 'string' && value.trim() ? value.trim() : ''
})
const proofPreviewStats = computed(() => {
  const artifact = selectedEditableTextArtifact.value
  if (!artifact) return `${textEditSnapshot.value.length.toLocaleString()} 字符`
  const label = artifact.kind === 'ocr_result' || artifact.kind === 'ocr_revision' ? 'OCR 文本' : '校对版本'
  return `${textEditSnapshot.value.length.toLocaleString()} 字符 · ${label} v${artifact.version} · ${formatDate(artifact.created_at)}`
})
const mergedCommentFeedback = computed(() => {
  const heading = '## 评论反馈参考'
  const start = reviewCopySuffix.value.indexOf(heading)
  return start < 0 ? '' : reviewCopySuffix.value.slice(start).trim()
})
const textHasUnsavedChanges = computed(() => editedText.value !== textEditSnapshot.value)
const transcriptComparisonChanges = computed(() => buildTranscriptChanges(
  transcriptComparison.value?.source_segments ?? [],
  editedText.value,
))
interface TranscriptDiffUnit {
  text: string
  startSeconds: number | null
  endSeconds: number | null
  startOffset: number | null
  endOffset: number | null
}

interface TranscriptDiffChange {
  id: number
  originalText: string
  currentText: string
  startSeconds: number | null
  endSeconds: number | null
  commonPrefix: string
  removedText: string
  insertedText: string
  commonSuffix: string
  currentStartOffset: number | null
  currentEndOffset: number | null
  currentEditorText: string
}

function splitTranscriptUnits(text: string, segments?: TranscriptComparisonData['source_segments']): TranscriptDiffUnit[] {
  const result: TranscriptDiffUnit[] = []
  const addText = (value: string, startSeconds: number | null, endSeconds: number | null, baseOffset: number | null): void => {
    const expression = /[^,，。！？!?；;\n]+[,，。！？!?；;]?/gu
    for (const match of value.matchAll(expression)) {
      const unit = match[0].trim()
      if (!unit) continue
      const leadingWhitespace = match[0].length - match[0].trimStart().length
      const startOffset = baseOffset === null || match.index === undefined ? null : baseOffset + match.index + leadingWhitespace
      result.push({
        text: unit,
        startSeconds,
        endSeconds,
        startOffset,
        endOffset: startOffset === null ? null : startOffset + unit.length,
      })
    }
  }
  if (segments?.length) {
    for (const segment of segments) {
      addText(segment.text, typeof segment.start_seconds === 'number' ? segment.start_seconds : null,
        typeof segment.end_seconds === 'number' ? segment.end_seconds : null, null)
    }
  } else {
    addText(text, null, null, 0)
  }
  return result
}

function makeTranscriptDiffChange(
  oldUnits: TranscriptDiffUnit[],
  newUnits: TranscriptDiffUnit[],
  id: number,
  currentBody: string,
  insertionOffset: number | null,
): TranscriptDiffChange | null {
  const originalText = oldUnits.map((unit) => unit.text).join('\n')
  const currentText = newUnits.map((unit) => unit.text).join('\n')
  if (originalText === currentText) return null
  const timed = oldUnits.filter((unit) => unit.startSeconds !== null && unit.endSeconds !== null)
  const prefixLimit = Math.min(originalText.length, currentText.length)
  let prefixLength = 0
  while (prefixLength < prefixLimit && originalText[prefixLength] === currentText[prefixLength]) prefixLength++
  let suffixLength = 0
  while (suffixLength < originalText.length - prefixLength
    && suffixLength < currentText.length - prefixLength
    && originalText[originalText.length - suffixLength - 1] === currentText[currentText.length - suffixLength - 1]) suffixLength++
  const currentStartOffset = newUnits.length ? newUnits[0].startOffset : insertionOffset
  const currentEndOffset = newUnits.length ? newUnits[newUnits.length - 1].endOffset : insertionOffset
  return {
    id,
    originalText,
    currentText,
    startSeconds: timed.length ? Math.min(...timed.map((unit) => unit.startSeconds as number)) : null,
    endSeconds: timed.length ? Math.max(...timed.map((unit) => unit.endSeconds as number)) : null,
    commonPrefix: originalText.slice(0, prefixLength),
    removedText: originalText.slice(prefixLength, originalText.length - suffixLength),
    insertedText: currentText.slice(prefixLength, currentText.length - suffixLength),
    commonSuffix: suffixLength ? originalText.slice(originalText.length - suffixLength) : '',
    currentStartOffset,
    currentEndOffset,
    currentEditorText: currentStartOffset !== null && currentEndOffset !== null
      ? currentBody.slice(currentStartOffset, currentEndOffset)
      : '',
  }
}

function buildTranscriptChanges(
  sourceSegments: TranscriptComparisonData['source_segments'],
  currentText: string,
): TranscriptDiffChange[] {
  const original = splitTranscriptUnits('', sourceSegments)
  const revised = splitTranscriptUnits(currentText)
  if (!original.length && !revised.length) return []
  const changes: TranscriptDiffChange[] = []
  const flushPair = (oldUnits: TranscriptDiffUnit[], newUnits: TranscriptDiffUnit[], insertionOffset: number | null): void => {
    if (oldUnits.length > 0 && oldUnits.length === newUnits.length) {
      for (let index = 0; index < oldUnits.length; index++) {
        const change = makeTranscriptDiffChange([oldUnits[index]], [newUnits[index]], changes.length, currentText, insertionOffset)
        if (change) changes.push(change)
      }
    } else {
      const change = makeTranscriptDiffChange(oldUnits, newUnits, changes.length, currentText, insertionOffset)
      if (change) changes.push(change)
    }
    oldUnits.length = 0
    newUnits.length = 0
  }

  if (original.length * revised.length > 1_500_000) {
    const oldUnits: TranscriptDiffUnit[] = []
    const newUnits: TranscriptDiffUnit[] = []
    for (let index = 0; index < Math.max(original.length, revised.length); index++) {
      if (original[index]?.text === revised[index]?.text) {
        flushPair(oldUnits, newUnits, revised[index]?.startOffset ?? currentText.length)
      } else {
        if (original[index]) oldUnits.push(original[index])
        if (revised[index]) newUnits.push(revised[index])
      }
    }
    flushPair(oldUnits, newUnits, currentText.length)
    return changes
  }

  const rows = Array.from({ length: original.length + 1 }, () => new Uint32Array(revised.length + 1))
  for (let oldIndex = original.length - 1; oldIndex >= 0; oldIndex--) {
    for (let newIndex = revised.length - 1; newIndex >= 0; newIndex--) {
      rows[oldIndex][newIndex] = original[oldIndex].text === revised[newIndex].text
        ? rows[oldIndex + 1][newIndex + 1] + 1
        : Math.max(rows[oldIndex + 1][newIndex], rows[oldIndex][newIndex + 1])
    }
  }

  const oldUnits: TranscriptDiffUnit[] = []
  const newUnits: TranscriptDiffUnit[] = []
  let oldIndex = 0
  let newIndex = 0
  while (oldIndex < original.length || newIndex < revised.length) {
    if (oldIndex < original.length && newIndex < revised.length
      && original[oldIndex].text === revised[newIndex].text) {
      flushPair(oldUnits, newUnits, revised[newIndex].startOffset ?? currentText.length)
      oldIndex++
      newIndex++
    } else if (newIndex < revised.length
      && (oldIndex >= original.length || rows[oldIndex][newIndex + 1] >= rows[oldIndex + 1][newIndex])) {
      newUnits.push(revised[newIndex++])
    } else {
      oldUnits.push(original[oldIndex++])
    }
  }
  flushPair(oldUnits, newUnits, currentText.length)
  return changes
}

async function restoreTranscriptChange(change: TranscriptDiffChange): Promise<void> {
  const start = change.currentStartOffset
  const end = change.currentEndOffset
  if (start === null || end === null || start < 0 || end < start || end > editedText.value.length) {
    transcriptUndoMessage.value = '无法定位这处正文差异，请重新打开差异面板后再试。'
    return
  }
  if (editedText.value.slice(start, end) !== change.currentEditorText) {
    transcriptUndoMessage.value = '正文已发生变化，请根据当前差异重新确认后再撤回。'
    return
  }
  editedText.value = `${editedText.value.slice(0, start)}${change.originalText}${editedText.value.slice(end)}`
  await nextTick()
  transcriptUndoMessage.value = '已将这处内容恢复为原始 ASR 文本；点击“保存”后才会生成新版本。'
}

function transcriptTimeLabel(start: number | null, end: number | null): string {
  if (start === null || end === null) return '时间未记录'
  return `约 ${start.toFixed(1)}–${end.toFixed(1)} 秒`
}

function selectDetailTab(tab: DetailTab): void {
  activeDetailTab.value = tab
}

async function editArtifact(artifact: TaskArtifact): Promise<void> {
  if (['transcript', 'transcript_draft', 'transcript_revision', 'ocr_result', 'ocr_revision'].includes(artifact.kind)) {
    if (textHasUnsavedChanges.value && !window.confirm('当前文案有未保存的修改，切换版本会放弃这些修改。继续切换吗？')) return
    selectDetailTab('proof')
    await loadTextPreview(artifact.id)
  } else if (['script', 'script_revision', 'final_script'].includes(artifact.kind)) {
    selectDetailTab('scripts')
    await nextTick()
    await scriptEditor.value?.openArtifact(artifact.id)
  } else if (artifact.kind.startsWith('knowledge_card')) {
    selectDetailTab('knowledge')
    await nextTick()
    await knowledgeEditor.value?.openArtifact(artifact.id)
    document.querySelector('#knowledge-card-title')?.scrollIntoView({ block: 'start' })
  }
}

async function openQueryArtifactIfRequested(): Promise<void> {
  const artifactId = route.query.artifact
  if (typeof artifactId !== 'string' || !artifactId || artifactId === autoOpenedQueryArtifactId) return
  const artifact = detail.value?.artifacts.find((item) => item.id === artifactId)
  if (!artifact || !['transcript', 'transcript_draft', 'transcript_revision'].includes(artifact.kind)) return
  autoOpenedQueryArtifactId = artifactId
  await editArtifact(artifact)
}

function handleDetailTabKeydown(event: KeyboardEvent, current: DetailTab): void {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return
  event.preventDefault()
  const index = detailTabs.findIndex((tab) => tab.id === current)
  const nextIndex = event.key === 'Home' ? 0
    : event.key === 'End' ? detailTabs.length - 1
      : (index + (event.key === 'ArrowRight' ? 1 : detailTabs.length - 1)) % detailTabs.length
  const next = detailTabs[nextIndex]
  activeDetailTab.value = next.id
  void nextTick(() => document.getElementById(`detail-tab-${next.id}`)?.focus())
}

function safeError(value: unknown): string {
  return value instanceof ApiError ? value.message : '无法读取任务详情，请稍后重试。'
}

async function createArticleFromScriptArtifact(artifact: TaskArtifact): Promise<void> {
  if (articleGenerationBusyId.value) return
  const title = typeof artifact.metadata.title === 'string' ? artifact.metadata.title : artifact.name
  if (!window.confirm(`将已审核定稿「${title}」发送给本机当前配置的文本模型，生成可编辑博文。模型费用未知。确认本次调用？`)) return
  articleGenerationBusyId.value = artifact.id
  articleGenerationError.value = ''
  try {
    const article = await api.createArticleFromScript(artifact.id, true)
    await router.push({ name: 'article-edit', params: { articleId: article.id } })
  } catch (cause) {
    articleGenerationError.value = safeError(cause)
  } finally {
    articleGenerationBusyId.value = ''
  }
}

function statusLabel(value: string): string {
  const labels: Record<string, string> = {
    queued: '排队中', running: '处理中', interrupted: '已中断', completed: '已完成',
    partial: '部分完成', failed: '失败', blocked: '受阻', cancelled: '已取消', skipped: '已跳过',
    pending: '等待中', awaiting_authorization: '等待继续',
  }
  return labels[value] ?? '未知状态'
}

function statusClass(value: string): string {
  if (['failed', 'blocked'].includes(value)) return 'failed'
  if (['queued', 'running', 'interrupted', 'partial', 'cancelled', 'awaiting_authorization'].includes(value)) return 'warn'
  return ''
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '未获取'
  const parsed = new Date(value)
  return Number.isNaN(parsed.getTime()) ? '日期未知' : parsed.toLocaleString('zh-CN')
}

function videoMetadataText(key: string): string | null {
  const value = videoMetadata.value[key]
  return typeof value === 'string' && value.trim() ? value.trim() : null
}

function formatDuration(value: unknown): string {
  if (typeof value !== 'number' || !Number.isFinite(value) || value <= 0) return '未获取'
  const totalSeconds = Math.round(value)
  const hours = Math.floor(totalSeconds / 3600)
  const minutes = Math.floor((totalSeconds % 3600) / 60)
  const seconds = totalSeconds % 60
  if (hours) return `${hours} 小时 ${minutes} 分 ${seconds} 秒`
  if (minutes) return `${minutes} 分 ${seconds} 秒`
  return `${seconds} 秒`
}

function platformLabel(value: string | null): string {
  if (value === 'douyin') return '抖音'
  if (value === 'bilibili') return 'B 站'
  return value || '未获取'
}

function archivePathLabel(value: string | null): string {
  if (value) return value
  return detail.value?.asset.archived_at ? '旧归档路径位于当前目录之外，未在页面展示。' : '尚未生成归档文件。'
}

function textArtifactLabel(artifact: TaskDetail['artifacts'][number]): string {
  if (artifact.kind === 'transcript_revision') return artifact.metadata.review_copy === true ? '人工校对稿（推荐）' : '人工修订稿'
  if (artifact.kind === 'transcript_draft') return artifact.metadata.ocr_is_separate_evidence === true ? 'AI 校对稿（含画面参考）' : 'AI 校对稿（语音）'
  if (artifact.kind === 'transcript') return '原始语音转写'
  return '画面文字识别（OCR）'
}

function modelRunOutcomeKey(run: TaskDetail['model_runs'][number]): string {
  if (run.error_code === 'provider_timeout') return 'timeout'
  if (run.status === 'completed') return 'completed'
  if (run.status === 'running') return 'running'
  if (run.status === 'interrupted') return 'interrupted'
  if (run.status === 'cancelled') return 'cancelled'
  if (run.status === 'failed') return 'failed'
  return 'unknown'
}

function modelRunStatusLabel(run: TaskDetail['model_runs'][number]): string {
  const labels: Record<string, string> = {
    completed: '模型已返回', running: '处理中', timeout: '超时，结果未知',
    failed: '调用失败', interrupted: '已中断', cancelled: '已取消', unknown: '状态未知',
  }
  return labels[modelRunOutcomeKey(run)] ?? '状态未知'
}

function modelRunOutcomeSummary(runs: TaskDetail['model_runs']): string {
  const labels: Record<string, string> = {
    completed: '次已返回', running: '次处理中', timeout: '次超时', failed: '次失败',
    interrupted: '次中断', cancelled: '次取消', unknown: '次状态未知',
  }
  const counts = new Map<string, number>()
  for (const run of runs) {
    const outcome = modelRunOutcomeKey(run)
    counts.set(outcome, (counts.get(outcome) ?? 0) + 1)
  }
  return ['completed', 'running', 'timeout', 'failed', 'interrupted', 'cancelled', 'unknown']
    .filter(outcome => counts.has(outcome))
    .map(outcome => `${counts.get(outcome)} ${labels[outcome]}`)
    .join(' · ')
}

function modelRunProviderLabel(providerId: string): string {
  const labels: Record<string, string> = {
    doubao_cli: '豆包', deepseek: 'DeepSeek', zhipu: '智谱 AI',
  }
  return labels[providerId] ?? '模型服务'
}

function modelRunOperationLabel(run: TaskDetail['model_runs'][number]): string {
  const operation = modelRunInputDetail(run).operation
  if (operation === 'article_from_final_script') return '根据定稿生成文章'
  if (operation === 'article_from_pasted_script') return '根据文案生成文章'
  return '其他模型调用'
}

function modelRunDuration(run: TaskDetail['model_runs'][number]): string | null {
  const started = Date.parse(run.created_at)
  const finished = run.finished_at ? Date.parse(run.finished_at) : run.status === 'running' ? taskDurationNow.value : NaN
  if (!Number.isFinite(started) || !Number.isFinite(finished) || finished < started) return null
  return formatDuration((finished - started) / 1000)
}

function modelRunErrorMessage(run: TaskDetail['model_runs'][number]): string | null {
  if (!run.error_code) return null
  const messages: Record<string, string> = {
    provider_not_configured: '尚未配置有效的模型凭据。',
    unsupported_capability: '当前模型不支持这个处理步骤。',
    invalid_input: '提交给模型的材料格式无效。',
    authentication_failed: '模型服务凭据无效或已失效。',
    rate_limited: '模型服务暂时达到请求限制，请稍后再试。',
    request_rejected: '模型服务拒绝了本次请求，请检查材料或模型配置。',
    payload_too_large: '单段材料超过模型服务的大小限制。',
    provider_unavailable: '模型服务暂时不可用，请稍后再试。',
    provider_timeout: '请求超时，无法确认服务端是否完成处理。',
    provider_network_error: '无法连接模型服务，请检查网络后再试。',
    invalid_provider_response: '模型服务返回了无法识别的结果。',
    doubao_cli_not_installed: '未检测到可运行的豆包。',
    doubao_cli_unsupported: '当前豆包版本不受支持。',
    doubao_not_logged_in: '豆包尚未登录或登录已失效。',
    doubao_model_unavailable: '所选豆包模型不属于当前登录账号。',
    doubao_cli_busy: '豆包正忙，请稍后再试。',
    doubao_interaction_required: '豆包请求人工确认，本步骤已停止。',
    model_call_failed: '模型调用未完成，可在技术信息中查看错误分类。',
    provider_error: '模型服务未能完成本次调用。',
    cancelled: '本次模型调用已取消。',
    step_skipped: '本步骤已跳过。',
  }
  return messages[run.error_code] ?? '模型调用未完成，可在技术信息中查看错误分类。'
}

function modelRunStepMessage(step: TaskStep): string {
  return (step.message ?? '')
    .replace(/generated artifact size is invalid/g, '生成的产物大小无效')
    .replace(/^评论分析部分完成[：:]\s*/, '')
}

function modelRunNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return null
}

function modelRunUsage(run: TaskDetail['model_runs'][number]): string | null {
  const usage = run.usage
  const inputTokens = modelRunNumber(usage.input_tokens)
  const outputTokens = modelRunNumber(usage.output_tokens)
  const audioSeconds = modelRunNumber(usage.audio_seconds)
  const imageCount = modelRunNumber(usage.image_count)
  const parts: string[] = []
  if (inputTokens !== null || outputTokens !== null) {
    parts.push(`输入 ${inputTokens ?? '未知'} token · 输出 ${outputTokens ?? '未知'} token`)
  }
  if (audioSeconds !== null) parts.push(`音频 ${formatDuration(audioSeconds)}`)
  if (imageCount !== null) parts.push(`图片 ${imageCount} 张`)
  return parts.length ? parts.join(' · ') : null
}

function modelRunCost(run: TaskDetail['model_runs'][number]): string | null {
  const cost = run.cost
  if (!cost || cost.known !== true) return null
  const amount = modelRunNumber(cost.amount)
  if (amount === null) return null
  const currency = cost.currency === 'CNY' ? '¥' : typeof cost.currency === 'string' ? `${cost.currency} ` : ''
  const displayAmount = amount.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 10, useGrouping: false })
  return `费用 ${currency}${displayAmount}`
}

function modelRunInputDetail(run: TaskDetail['model_runs'][number]): Record<string, unknown> {
  const value = run.usage.input_detail
  return value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
}

function modelArtifactLabel(id: string): string {
  const artifact = detail.value?.artifacts.find(item => item.id === id)
  if (!artifact) return '任务材料'
  if (artifact.kind === 'note' && artifact.metadata.scope === 'comments') return '评论资料'
  if (artifact.kind === 'comment_analysis_json') return '评论分析结果'
  if (artifact.kind === 'transcript') return '原始转写'
  if (artifact.kind === 'transcript_draft') return '转写校对稿'
  if (artifact.kind === 'video') return '视频素材'
  if (artifact.kind === 'video_cover') return '视频封面'
  if (artifact.kind === 'asr_audio_chunk') return '音频分片'
  return artifact.name || '任务材料'
}

function formatClockSeconds(value: number): string {
  const total = Math.max(0, Math.round(value))
  const minutes = Math.floor(total / 60)
  const seconds = total % 60
  return `${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
}

function modelRunInputSummary(run: TaskDetail['model_runs'][number]): string {
  const input = modelRunInputDetail(run)
  const sources = [...new Set(run.artifact_ids.map(modelArtifactLabel))]
  const details: string[] = []
  const commentCount = modelRunNumber(input.comment_count)
  const batchIndex = modelRunNumber(input.batch_index)
  const batchCount = modelRunNumber(input.batch_count)
  const frameCount = modelRunNumber(input.frame_count)
  const chunkIndex = modelRunNumber(input.chunk_index)
  const chunkCount = modelRunNumber(input.chunk_count)

  if (commentCount !== null) details.push(`${commentCount} 条评论`)
  if (batchIndex !== null && batchCount !== null) details.push(`第 ${batchIndex}/${batchCount} 批`)
  if (frameCount !== null) details.push(`${frameCount} 帧画面`)
  if (chunkIndex !== null && chunkCount !== null) {
    const start = modelRunNumber(input.start_seconds)
    const end = modelRunNumber(input.end_seconds)
    const kind = start !== null && end !== null ? '音频' : '内容'
    const timeRange = start !== null && end !== null ? ` · ${formatClockSeconds(start)}–${formatClockSeconds(end)}` : ''
    details.push(`第 ${chunkIndex}/${chunkCount} 段${kind}${timeRange}`)
  }
  if (Array.isArray(input.style_names)) {
    const names = input.style_names.filter((value): value is string => typeof value === 'string' && value.trim().length > 0)
    if (names.length) details.push(`风格：${names.join('、')}`)
  }
  if (Array.isArray(input.reference_documents) && input.reference_documents.length) {
    details.push(`${input.reference_documents.length} 份参考资料`)
  }
  if (Array.isArray(input.sampled_at_seconds) && input.sampled_at_seconds.length) {
    const samples = input.sampled_at_seconds
      .map(modelRunNumber)
      .filter((value): value is number => value !== null)
      .slice(0, 4)
      .map(formatClockSeconds)
    if (samples.length) details.push(`画面采样 ${samples.join('、')}${input.sampled_at_seconds.length > samples.length ? '…' : ''}`)
  }
  return [...sources, ...details].join(' · ') || '任务材料'
}

function modelRunClientRequestId(run: TaskDetail['model_runs'][number]): string | null {
  const id = modelRunInputDetail(run).client_request_id
  return typeof id === 'string' && id ? id : null
}

function schedulePoll(): void {
  if (pollTimer) clearTimeout(pollTimer)
  syncTaskDurationTimer()
  if (!tabActive || !taskActive.value || !taskId.value) return
  pollTimer = setTimeout(() => void loadTask(false), 2000)
}

function syncTaskDurationTimer(): void {
  if (tabActive && detail.value?.task.status === 'running') {
    if (!taskDurationTimer) {
      taskDurationNow.value = Date.now()
      taskDurationTimer = setInterval(() => { taskDurationNow.value = Date.now() }, 1000)
    }
    return
  }
  if (taskDurationTimer) clearInterval(taskDurationTimer)
  taskDurationTimer = undefined
}

function pauseTab(): void {
  if (!tabActive) return
  tabActive = false
  requestSequence++
  if (pollTimer) clearTimeout(pollTimer)
  pollTimer = undefined
  syncTaskDurationTimer()
}

function resumeTab(): void {
  if (tabActive) return
  tabActive = true
  void loadTask(false)
}

async function loadTask(initial = true): Promise<void> {
  const id = taskId.value
  if (!id) {
    detail.value = null
    error.value = '缺少任务标识。'
    return
  }
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  if (initial) loading.value = true
  error.value = ''
  try {
    const result = await api.getTask(id)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    commentState.value = result.comment_state ?? null
    void openQueryArtifactIfRequested()
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence) {
      error.value = safeError(cause)
      if (!initial) schedulePoll()
    }
  } finally {
    if (sequence === requestSequence) {
      loading.value = false
    }
  }
}

async function cancelTask(): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    const result = await api.cancelTask(id)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}

async function skipStep(stepId: string): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    const result = await api.skipTaskStep(id, stepId)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}

async function openTaskFolder(): Promise<void> {
  if (!detail.value || taskFolderBusy.value) return
  taskFolderBusy.value = true
  taskFolderMessage.value = ''
  try {
    await api.openTaskFolder(detail.value.task.id)
    taskFolderMessage.value = '已在文件管理器中打开任务目录。'
  } catch (cause) {
    taskFolderMessage.value = safeError(cause)
  } finally {
    taskFolderBusy.value = false
  }
}

async function retryStep(
  stepId: string,
  ocrAction?: 'continue' | 'restart',
  transcriptionAuthorized = false,
  downloadQuality?: '720p',
  knowledgeCardCliAuthorized = false,
  textAiCliAuthorized = knowledgeCardCliAuthorized,
): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    const result = await api.retryStep(id, stepId, ocrAction, transcriptionAuthorized, downloadQuality, knowledgeCardCliAuthorized, textAiCliAuthorized)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}

async function showModelRuns(): Promise<void> {
  stepDetailsExpanded.value = true
  await nextTick()
  const disclosure = modelRunDisclosure.value
  if (!disclosure) return
  disclosure.open = true
  await nextTick()
  disclosure.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

async function startCommentAnalysis(options: CommentAnalysisOptions, previewRevision: string): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    await api.startCommentAnalysis(id, true, options, previewRevision)
    const result = await api.getTask(id)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}


async function authorizeCommentAnalysis(stepId: string, artifactId: string): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    await api.authorizeCommentAnalysis(id, stepId, artifactId)
    if (sequence !== requestSequence || id !== taskId.value) return
    const result = await api.getTask(id)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}

async function reconfigureComments(
  stepId: string,
  settings: { sort_order: 'likes_desc' | 'time_desc' | 'time_asc'; include_replies: boolean; reanalyze_comments: boolean },
): Promise<void> {
  if (!detail.value || actionBusy.value) return
  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  actionBusy.value = true
  actionError.value = ''
  try {
    const result = await api.reconfigureCommentCollection(id, stepId, settings)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    commentState.value = result.comment_state ?? null
    commentBrowserRefreshKey.value++
    schedulePoll()
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) actionError.value = safeError(cause)
  } finally {
    if (sequence === requestSequence && id === taskId.value) actionBusy.value = false
  }
}

async function regenerateTranscriptDraft(): Promise<void> {
  if (!detail.value || transcriptReconcileBusy.value || !canReconcileTranscript.value) return
  if (textHasUnsavedChanges.value && !window.confirm('当前文案有未保存的修改。重新校对后会切换到新生成的草稿，未保存的内容将丢失。继续吗？')) return

  const id = detail.value.task.id
  const sequence = ++requestSequence
  if (pollTimer) clearTimeout(pollTimer)
  transcriptReconcileBusy.value = true
  transcriptReconcileMessage.value = ''
  try {
    const result = await api.reconcileTranscript(id)
    if (sequence !== requestSequence || id !== taskId.value) return
    detail.value = result
    const drafts = result.artifacts
      .filter((artifact) => artifact.kind === 'transcript_draft')
      .sort((left, right) => left.created_at.localeCompare(right.created_at) || left.version - right.version)
    const newestDraft = drafts[drafts.length - 1]
    if (newestDraft) {
      await loadTextPreview(newestDraft.id)
      if (sequence !== requestSequence || id !== taskId.value) return
      transcriptReconcileMessage.value = '已生成并打开最新校对草稿；原始 ASR 与 OCR 成果保持不变。'
    } else {
      transcriptReconcileMessage.value = '重新校对已完成，但没有找到新生成的校对版本；请刷新任务资料。'
    }
  } catch (cause) {
    if (sequence === requestSequence && id === taskId.value) {
      transcriptReconcileMessage.value = safeError(cause)
    }
  } finally {
    if (sequence === requestSequence && id === taskId.value) transcriptReconcileBusy.value = false
  }
}

function extractReviewCopyBody(markdown: string): string {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  const heading = lines.findIndex((line) => line.trim() === '## 校对文案')
  if (heading < 0) return markdown.trim()
  const evidenceHeadings = new Set([
    '## OCR 证据支持的自动校正（待人工复核）',
    '## 画面文字证据（OCR）',
    '## 人工核对提示',
    '## 评论反馈参考',
  ])
  let end = lines.findIndex((line, index) => index > heading && evidenceHeadings.has(line.trim()))
  if (end < 0) end = lines.length
  return lines.slice(heading + 1, end)
    .filter((line) => !line.trim().startsWith('字数：'))
    .join('\n')
    .trim()
}

function extractReviewCopySuffix(markdown: string): string {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n')
  const heading = lines.findIndex((line) => line.trim() === '## 校对文案')
  if (heading < 0) return ''
  const evidenceHeadings = new Set([
    '## OCR 证据支持的自动校正（待人工复核）',
    '## 画面文字证据（OCR）',
    '## 人工核对提示',
    '## 评论反馈参考',
  ])
  const start = lines.findIndex((line, index) => index > heading && evidenceHeadings.has(line.trim()))
  return start < 0 ? '' : lines.slice(start).join('\n').trim()
}

function reviewCopyMarkdown(body: string, suffix: string): string {
  const appendix = suffix.trim()
  return `# 视频资料 · 转写校对稿\n\n## 校对文案\n\n${body.trim()}\n${appendix ? `\n${appendix}\n` : ''}`
}

async function loadTranscriptComparison(artifactId: string): Promise<void> {
  const sequence = ++transcriptComparisonSequence
  const taskIdValue = detail.value?.task.id
  if (!taskIdValue) return
  transcriptComparisonBusy.value = true
  transcriptComparisonMessage.value = ''
  try {
    const result = await api.getTranscriptComparison(taskIdValue, artifactId)
    if (sequence !== transcriptComparisonSequence || taskIdValue !== taskId.value) return
    transcriptComparison.value = result
  } catch (cause) {
    if (sequence === transcriptComparisonSequence && taskIdValue === taskId.value) {
      transcriptComparison.value = null
      transcriptComparisonMessage.value = safeError(cause)
    }
  } finally {
    if (sequence === transcriptComparisonSequence && taskIdValue === taskId.value) transcriptComparisonBusy.value = false
  }
}

async function openTranscriptComparison(): Promise<void> {
  if (!reviewCopyEditorActive.value || !editableArtifactId.value || transcriptComparisonBusy.value) return
  transcriptComparisonOpen.value = true
  if (transcriptComparison.value?.artifact_id !== editableArtifactId.value) {
    await loadTranscriptComparison(editableArtifactId.value)
  }
}

async function loadFullOcrEvidence(event: Event): Promise<void> {
  const details = event.currentTarget as HTMLDetailsElement
  if (!details.open || fullOcrEvidenceBusy.value) return
  const artifactId = transcriptComparison.value?.ocr_result_artifact_id
  if (!artifactId) {
    fullOcrEvidenceMessage.value = '当前校对版本没有关联的 OCR 结果文件。'
    return
  }
  if (fullOcrEvidenceContent.value) return
  fullOcrEvidenceBusy.value = true
  fullOcrEvidenceMessage.value = ''
  try {
    const result = await api.getTextArtifact(artifactId)
    if (transcriptComparison.value?.ocr_result_artifact_id !== artifactId) return
    fullOcrEvidenceContent.value = result.content
  } catch (cause) {
    fullOcrEvidenceMessage.value = safeError(cause)
  } finally {
    fullOcrEvidenceBusy.value = false
  }
}

async function loadTextPreview(artifactId: string): Promise<void> {
  if (!artifactId || textSaveBusy.value) return
  const sequence = ++textPreviewSequence
  textPreviewBusy.value = true
  textSaveMessage.value = ''
  textCopyMessage.value = ''
  try {
    const result = await api.getTextArtifact(artifactId)
    if (sequence !== textPreviewSequence) return
    const artifact = detail.value?.artifacts.find((item) => item.id === artifactId)
    const reviewCopy = artifact?.kind === 'transcript_draft' || artifact?.metadata.review_copy === true
    const editorContent = reviewCopy ? extractReviewCopyBody(result.content) : result.content
    reviewCopySuffix.value = reviewCopy ? extractReviewCopySuffix(result.content) : ''
    editableArtifactId.value = artifactId
    editedText.value = editorContent
    editExpectedSha256.value = result.sha256
    textEditSnapshot.value = editorContent
    loadedTextArtifactId.value = artifactId
    proofViewMode.value = 'preview'
  } catch (cause) {
    if (sequence === textPreviewSequence) {
      editableArtifactId.value = loadedTextArtifactId.value
      textSaveMessage.value = safeError(cause)
    }
  } finally {
    if (sequence === textPreviewSequence) textPreviewBusy.value = false
  }
}

async function copySelectedText(): Promise<void> {
  const content = editedText.value
  if (!content.trim()) {
    textCopyMessage.value = '当前版本没有可复制的文本。'
    return
  }
  try {
    let copied = false
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(content)
        copied = true
      } catch {
        // Clipboard API may be unavailable in a local browser context; try the legacy copy command.
      }
    }
    if (!copied) {
      const textarea = document.createElement('textarea')
      textarea.value = content
      textarea.setAttribute('readonly', '')
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      textarea.style.pointerEvents = 'none'
      document.body.appendChild(textarea)
      try {
        textarea.select()
        copied = document.execCommand('copy')
      } finally {
        textarea.remove()
      }
    }
    if (!copied) throw new Error('Clipboard copy command failed')
    textCopyMessage.value = '已复制当前版本的完整文本。'
  } catch {
    textCopyMessage.value = '复制失败，请检查浏览器剪贴板权限后重试。'
  }
}

function beginTextEdit(): void {
  proofViewMode.value = 'edit'
}

function cancelTextEdit(): void {
  if (textHasUnsavedChanges.value && !window.confirm('当前有未保存的修改，取消编辑将放弃这些修改。继续吗？')) return
  editedText.value = textEditSnapshot.value
  textSaveMessage.value = ''
  proofViewMode.value = 'preview'
}

function chooseImportLibrary(libraries: ObsidianOutputDirectory[]): Promise<string | null> {
  vaultImportLibraries.value = libraries
  vaultImportDialogOpen.value = true
  return new Promise((resolve) => {
    vaultImportLibraryResolve = resolve
  })
}

function confirmImportLibrary(libraryName: string): void {
  const resolve = vaultImportLibraryResolve
  vaultImportLibraryResolve = null
  vaultImportDialogOpen.value = false
  resolve?.(libraryName)
}

function cancelImportLibrary(): void {
  const resolve = vaultImportLibraryResolve
  vaultImportLibraryResolve = null
  vaultImportDialogOpen.value = false
  resolve?.(null)
}

async function importToVault(): Promise<void> {
  const artifact = selectedEditableTextArtifact.value
  if (!artifact || textPreviewBusy.value || textSaveBusy.value || vaultImportBusy.value) return
  if (proofViewMode.value !== 'preview') return
  vaultImportMessage.value = ''
  const managedPath = selectedVaultNotePath.value
  let libraryName: string | null = null
  if (!managedPath) {
    try {
      const configured = await api.getConfig()
      const libraries = configured.settings.obsidian_output_directories ?? []
      if (libraries.length > 1) {
        libraryName = await chooseImportLibrary(libraries)
        if (!libraryName) return
      } else {
        libraryName = libraries[0]?.name ?? null
      }
    } catch {
      // 读取设置失败时仍尝试导入；后端会返回明确的失败原因。
      libraryName = null
    }
  }
  vaultImportBusy.value = true
  try {
    const result = await api.importArtifactToVault(artifact.id, artifact.sha256, {
      libraryName,
      relativePath: managedPath || null,
    })
    if (result.written) {
      const updated = await api.getTask(taskId.value)
      if (taskId.value && updated.task.id === taskId.value) detail.value = updated
      vaultImportMessage.value = result.library_name
        ? `已导入「${result.library_name}」：${result.path}`
        : `已导入：${result.path}`
    } else {
      vaultImportMessage.value = result.reason ?? '未能写入知识库。'
    }
  } catch (cause) {
    vaultImportMessage.value = safeError(cause)
  } finally {
    vaultImportBusy.value = false
  }
}

async function openVaultNote(reveal: boolean): Promise<void> {
  const artifact = selectedEditableTextArtifact.value
  if (!artifact || !selectedVaultNotePath.value || vaultImportBusy.value) return
  vaultImportBusy.value = true
  try {
    await api.openVaultNote(artifact.id, reveal)
    vaultImportMessage.value = reveal ? '已在文件管理器中定位知识库笔记。' : '已用系统默认程序打开知识库笔记。'
  } catch (cause) {
    vaultImportMessage.value = safeError(cause)
  } finally {
    vaultImportBusy.value = false
  }
}

function handleTextArtifactChange(event: Event): void {
  const nextArtifactId = (event.target as HTMLSelectElement).value
  if (!nextArtifactId || nextArtifactId === loadedTextArtifactId.value) return
  if (textHasUnsavedChanges.value && !window.confirm('当前文案有未保存的修改，切换版本会放弃这些修改。继续切换吗？')) {
    editableArtifactId.value = loadedTextArtifactId.value
    return
  }
  void loadTextPreview(nextArtifactId)
}

async function saveTextRevision(): Promise<void> {
  if (!editableArtifactId.value || !editExpectedSha256.value || textSaveBusy.value) return
  textPreviewSequence++
  textSaveBusy.value = true
  textSaveMessage.value = ''
  const content = reviewCopyEditorActive.value ? reviewCopyMarkdown(editedText.value, reviewCopySuffix.value) : editedText.value
  try {
    const revision = await api.saveTextArtifactRevision(
      editableArtifactId.value,
      editExpectedSha256.value,
      content,
    )
    const updated = await api.getTask(taskId.value)
    detail.value = updated
    editableArtifactId.value = revision.id
    loadedTextArtifactId.value = revision.id
    editExpectedSha256.value = revision.sha256
    textEditSnapshot.value = editedText.value
    proofViewMode.value = 'preview'
    textSaveMessage.value = revision.metadata.conflict_copy === true
      ? '检测到原文件被外部修改；你的内容已单独另存为冲突版本，没有覆盖原文件。'
      : '人工校对版本已另存；原始 ASR/OCR 产物保持不变。'
  } catch (cause) {
    textSaveMessage.value = safeError(cause)
  } finally {
    textSaveBusy.value = false
  }
}

async function createVideoNotes(): Promise<void> {
  if (!detail.value || !selectedReviewedTranscriptId.value || videoNotesBusy.value) return
  videoNotesBusy.value = true
  videoNotesMessage.value = ''
  try {
    const artifact = await api.createVideoNotes(detail.value.task.id, selectedReviewedTranscriptId.value)
    detail.value = await api.getTask(detail.value.task.id)
    videoNotesMessage.value = `已另存 ${artifact.relative_path ?? artifact.name}；已有文件未覆盖。`
  } catch (cause) {
    videoNotesMessage.value = safeError(cause)
  } finally {
    videoNotesBusy.value = false
  }
}

async function previewVaultArtifact(): Promise<void> {
  if (!selectedVaultArtifact.value || !vaultTargetPath.value.trim() || vaultBusy.value) return
  vaultBusy.value = true
  vaultMessage.value = ''
  vaultPreview.value = null
  try {
    vaultPreview.value = await api.previewVaultWrite(
      selectedVaultArtifact.value,
      vaultTargetPath.value.trim(),
      vaultLibraryName.value || null,
    )
    if (vaultPreview.value.conflict && vaultPreview.value.suggested_path) {
      vaultMessage.value = '目标文件已存在且内容不同；工作台不会覆盖。可以使用建议路径另存。'
    } else if (vaultPreview.value.exists) {
      vaultMessage.value = '目标内容已与所选产物一致；确认写入后不会改动文件。'
    } else {
      vaultMessage.value = '目标路径为空；确认预览内容后才会新建 Markdown。'
    }
  } catch (cause) {
    vaultMessage.value = safeError(cause)
  } finally {
    vaultBusy.value = false
  }
}

async function saveVaultArtifact(): Promise<void> {
  const preview = vaultPreview.value
  if (!preview || preview.conflict || vaultBusy.value) return
  if (!window.confirm(`确认将「${preview.title}」写入知识库的 ${preview.target_path}？`)) return
  vaultBusy.value = true
  vaultMessage.value = ''
  try {
    const result = await api.writeVaultNote(
      selectedVaultArtifact.value,
      preview.target_path,
      preview.exists ? preview.current_sha256 : null,
      vaultLibraryName.value || null,
    )
    if (result.written) {
      vaultMessage.value = result.library_name ? `已写入「${result.library_name}」：${result.path}` : `已写入：${result.path}`
      vaultPreview.value = null
    } else {
      vaultMessage.value = `${result.reason ?? '未写入。'} 建议另存为：${result.conflict_path ?? '请更换目标路径'}`
      if (result.conflict_path) vaultTargetPath.value = result.conflict_path
      vaultPreview.value = null
    }
  } catch (cause) {
    vaultMessage.value = safeError(cause)
  } finally {
    vaultBusy.value = false
  }
}

function useSuggestedVaultPath(): void {
  const suggested = vaultPreview.value?.suggested_path
  if (!suggested) return
  vaultTargetPath.value = suggested
  vaultPreview.value = null
  void previewVaultArtifact()
}

watch(taskId, () => {
  autoOpenedQueryArtifactId = ''
  stepDetailsExpanded.value = false
  titleExpanded.value = false
  descriptionExpanded.value = false
  textPreviewSequence++
  transcriptComparisonSequence++
  textPreviewBusy.value = false
  transcriptReconcileBusy.value = false
  transcriptReconcileMessage.value = ''
  transcriptComparison.value = null
  transcriptComparisonBusy.value = false
  transcriptComparisonOpen.value = false
  transcriptComparisonMessage.value = ''
  transcriptUndoMessage.value = ''
  fullOcrEvidenceBusy.value = false
  fullOcrEvidenceContent.value = ''
  fullOcrEvidenceMessage.value = ''
  loadedTextArtifactId.value = ''
  editableArtifactId.value = ''
  editedText.value = ''
  reviewCopySuffix.value = ''
  textEditSnapshot.value = ''
  proofViewMode.value = 'preview'
  vaultImportBusy.value = false
  vaultImportMessage.value = ''
  vaultImportDialogOpen.value = false
  vaultImportLibraryResolve = null
  actionBusy.value = false
  actionError.value = ''
  activeDetailTab.value = 'files'
  taskFolderMessage.value = ''
  void loadTask()
}, { immediate: true })
watch(() => route.query.artifact, () => {
  autoOpenedQueryArtifactId = ''
  if (detail.value?.task.id === taskId.value) void openQueryArtifactIfRequested()
})
watch(() => selectedEditableTextArtifact.value?.id, (artifactId) => {
  transcriptComparisonSequence++
  transcriptComparison.value = null
  transcriptComparisonOpen.value = false
  transcriptComparisonMessage.value = ''
  transcriptUndoMessage.value = ''
  fullOcrEvidenceContent.value = ''
  fullOcrEvidenceMessage.value = ''
  if (artifactId && reviewCopyEditorActive.value) void loadTranscriptComparison(artifactId)
})
watch(editedText, () => {
  textCopyMessage.value = ''
  transcriptUndoMessage.value = ''
})
watch(() => editableTextArtifacts.value.map((artifact) => artifact.id).join(','), () => {
  if (!proofingTextOptions.value.some((artifact) => artifact.id === editableArtifactId.value)) {
    editableArtifactId.value = proofingTextOptions.value[0]?.id ?? ''
    if (editableArtifactId.value) void loadTextPreview(editableArtifactId.value)
  }
})
watch(() => reviewedTranscriptArtifacts.value.map((artifact) => artifact.id).join(','), () => {
  if (!reviewedTranscriptArtifacts.value.some((artifact) => artifact.id === selectedReviewedTranscriptId.value)) {
    selectedReviewedTranscriptId.value = reviewedTranscriptArtifacts.value[reviewedTranscriptArtifacts.value.length - 1]?.id ?? ''
  }
})
watch(vaultArtifacts, (items) => {
  if (!items.some((artifact) => artifact.id === selectedVaultArtifact.value)) {
    selectedVaultArtifact.value = items[0]?.id ?? ''
    vaultPreview.value = null
  }
  if (!vaultTargetPath.value && items[0]) {
    const base = (detail.value?.asset.title || items[0].name.replace(/\.md$/i, '') || '知识卡')
      .replace(/[\\/:*?"<>|]/g, '_').trim().slice(0, 100)
    vaultTargetPath.value = `${base}.md`
  }
  if (items.length) void loadVaultLibraries()
}, { immediate: true })

async function loadVaultLibraries(): Promise<void> {
  try {
    const configured = await api.getConfig()
    vaultLibraries.value = configured.settings.obsidian_output_directories ?? []
    if (!vaultLibraries.value.some((library) => library.name === vaultLibraryName.value)) {
      vaultLibraryName.value = vaultLibraries.value[0]?.name ?? ''
    }
  } catch {
    // 读取设置失败时保持为空；写入预览会返回更明确的错误。
  }
}

function handleVaultLibraryChange(): void {
  vaultPreview.value = null
}
onActivated(resumeTab)
onDeactivated(pauseTab)
onBeforeUnmount(pauseTab)
</script>

<template>
  <div class="asset-detail-page">
    <div class="page-heading detail-page-heading">
      <div class="detail-heading-copy">
        <div class="detail-title-row">
          <h1 v-if="detail" id="asset-detail-title" class="asset-detail-title" :class="{ 'is-collapsed': titleCanExpand && !titleExpanded }">{{ displayTitle }}</h1>
          <button v-if="detail && titleCanExpand" class="text-button detail-title-toggle" type="button" aria-controls="asset-detail-title" :aria-expanded="titleExpanded" @click="titleExpanded = !titleExpanded">
            {{ titleExpanded ? '收起标题' : '展开标题' }}
          </button>
        </div>
        <div v-if="detail && displayDescription" class="detail-description-row">
          <p id="asset-detail-description" class="detail-description" :class="{ 'is-collapsed': descriptionCanExpand && !descriptionExpanded }">{{ displayDescription }}</p>
          <button v-if="descriptionCanExpand" class="text-button detail-description-toggle" type="button" aria-controls="asset-detail-description" :aria-expanded="descriptionExpanded" @click="descriptionExpanded = !descriptionExpanded">
            {{ descriptionExpanded ? '收起简介' : '展开简介' }}
          </button>
        </div>
        <p v-if="detail" class="lead">
          <span class="status-badge" :class="statusClass(detail.task.status)">{{ statusLabel(detail.task.status) }}</span>
          <span>{{ detail.asset.source_kind === 'file' ? '本地媒体' : platformLabel(detail.asset.platform) }}</span>
          <span v-if="detail.asset.source_kind === 'url' && detail.task.platform_access?.mode === 'account'">使用账号：{{ detail.task.platform_access.account_name || '历史采集登录态' }}</span>
          <span v-else-if="detail.asset.source_kind === 'url' && detail.task.platform_access">访问方式：匿名</span>
          <span>创建于 {{ formatDate(detail.task.created_at) }}</span>
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="button button-secondary" to="/history">返回素材档案</RouterLink>
        <button v-if="detail" class="button" type="button" :disabled="!canOpenTaskFolder || taskFolderBusy" @click="openTaskFolder">
          {{ taskFolderBusy ? '正在打开…' : '打开任务目录' }}
        </button>
      </div>
    </div>

    <div v-if="loading" class="panel panel-pad" role="status">正在读取本地任务详情…</div>
    <div v-else-if="error" class="info-box form-error" role="alert">
      <span>{{ error }}</span>
      <button class="text-button" type="button" @click="loadTask()">重新读取</button>
    </div>

    <template v-else-if="detail">
      <div class="detail-grid">
        <div class="detail-main">
      <section class="task-detail-progress" :class="{ 'has-attention': taskNeedsAttention }" aria-labelledby="detail-progress-title">
        <div class="task-progress-metric">
          <span id="detail-progress-title">步骤完成进度</span>
          <strong>{{ taskProgressPercent }}%</strong>
        </div>
        <div class="task-progress-main">
          <div class="task-progress-topline">
            <strong class="task-progress-step-count">{{ completedStepCount }} / {{ detail.task.steps.length }} 步完成<span v-if="partialStepCount"> · {{ partialStepCount }} 步部分完成</span><span v-if="skippedStepCount"> · {{ skippedStepCount }} 步跳过</span></strong>
            <div class="task-progress-state" :class="{ 'is-attention': taskNeedsAttention }">
              <span class="task-progress-state-mark" aria-hidden="true">{{ taskNeedsAttention ? '!' : detail.task.status === 'completed' ? '✓' : '·' }}</span>
              <span class="task-progress-state-copy">
                <span class="task-progress-state-heading">
                  <strong>{{ detail.task.status === 'completed' ? '全部步骤已完成' : currentStepLabel }}</strong>
                  <span v-if="mainWorkflowDurationLabel" class="task-progress-state-duration">主流程历时 {{ mainWorkflowDurationLabel }}</span>
                </span>
                <span v-if="detail.task.status === 'completed'">暂无运行步骤</span>
                <span v-else-if="taskNeedsAttention">请检查步骤与停止原因</span>
                <span v-else-if="taskActive">状态同步中</span>
                <span v-else>暂无运行步骤</span>
              </span>
            </div>
            <div class="task-progress-actions">
              <button class="task-progress-record-button" type="button" aria-controls="task-steps" :aria-expanded="stepDetailsExpanded" @click="stepDetailsExpanded = !stepDetailsExpanded">
                {{ stepDetailsExpanded ? '收起步骤记录' : `查看步骤与运行记录 · ${detail.task.steps.length} 步` }}
              </button>
              <button v-if="canCancel" class="button button-secondary button-small" type="button" :disabled="actionBusy" @click="cancelTask">
                {{ actionBusy ? '正在提交…' : '取消任务' }}
              </button>
            </div>
          </div>
          <div class="task-progress-segments" :class="{ 'is-indeterminate': progressIndeterminate }" role="progressbar" :aria-valuenow="progressIndeterminate ? undefined : taskProgressPercent" aria-valuemin="0" aria-valuemax="100" :aria-label="`任务进度 ${taskProgressPercent}%`" :aria-valuetext="`${completedStepCount} / ${detail.task.steps.length} 步完成，${taskProgressPercent}%${partialStepCount ? `，${partialStepCount} 步部分完成` : ''}`">
            <span v-for="step in detail.task.steps" :key="step.id" class="task-progress-segment" :class="progressSegmentClass(step)" aria-hidden="true">
              <span :style="{ width: `${progressSegmentPercent(step)}%` }"></span>
            </span>
            <span v-if="!detail.task.steps.length" class="task-progress-segment" aria-hidden="true"></span>
            <span v-if="progressIndeterminate" class="task-progress-indeterminate" aria-hidden="true"></span>
          </div>
          <p v-if="taskActive || taskNeedsAttention" class="task-progress-message">{{ liveProgressMessage }}</p>
          <p v-if="taskActive" class="task-progress-help">{{ taskProgressHelp }}</p>
        </div>
        <div id="task-steps" class="task-step-disclosure" :hidden="!stepDetailsExpanded">
          <TaskSteps :task="detail.task" :artifacts="detail.artifacts" :consents="detail.consents" :model-runs="detail.model_runs" :text-ai-execution="detail.text_ai_execution" :knowledge-card-execution="detail.knowledge_card_execution" :transcription-config="detail.transcription_config" :comment-state="commentState" :busy="actionBusy" @retry="retryStep" @skip="skipStep" @reauthorize-comments="authorizeCommentAnalysis" @reconfigure-comments="reconfigureComments" @view-model-runs="showModelRuns" />
          <details v-if="detail.model_runs.length" ref="modelRunDisclosure" class="model-run-disclosure">
            <summary id="model-runs-title">模型调用记录 · {{ modelRunOverview }}</summary>
            <p class="model-run-note">只显示服务商已返回的用量数据；实际费用请以服务商账单为准。</p>
            <div class="model-run-groups">
              <details v-for="group in modelRunGroups" :key="group.id" class="model-run-group" :open="group.runs.length === 1">
                <summary class="model-run-group-summary">
                  <strong>{{ group.label }}</strong>
                  <span>{{ group.runs.length }} 次调用 · {{ modelRunOutcomeSummary(group.runs) }}</span>
                </summary>
                <div v-if="group.step && group.step.status !== 'completed'" class="model-run-step-result" :class="statusClass(group.step.status)">
                  <strong>步骤结果：{{ statusLabel(group.step.status) }}</strong>
                  <span v-if="group.step.message">{{ modelRunStepMessage(group.step) }}</span>
                </div>
                <ul class="model-run-list">
                  <li v-for="(run, index) in group.runs" :key="run.id" class="model-run-item">
                    <div class="model-run-item-head">
                      <div class="model-run-item-title">
                        <strong>{{ modelRunProviderLabel(run.provider_id) }}</strong>
                        <span>第 {{ index + 1 }} 次调用</span>
                      </div>
                      <span class="status-badge" :class="statusClass(run.status)">{{ modelRunStatusLabel(run) }}</span>
                    </div>
                    <p class="model-run-meta">输入：{{ modelRunInputSummary(run) }}</p>
                    <p v-if="modelRunDuration(run)" class="model-run-meta">耗时：{{ modelRunDuration(run) }}</p>
                    <p v-if="modelRunUsage(run)" class="model-run-meta">用量：{{ modelRunUsage(run) }}</p>
                    <p v-if="modelRunCost(run)" class="model-run-meta">{{ modelRunCost(run) }}</p>
                    <p v-if="modelRunErrorMessage(run)" class="model-run-error">{{ modelRunErrorMessage(run) }}</p>
                    <details class="model-run-technical">
                      <summary>技术信息</summary>
                      <dl>
                        <div><dt>服务商</dt><dd><code>{{ run.provider_id }}</code></dd></div>
                        <div><dt>模型</dt><dd><code>{{ run.model_id }}</code></dd></div>
                        <div v-if="run.request_id"><dt>服务商请求 ID</dt><dd><code>{{ run.request_id }}</code></dd></div>
                        <div v-if="modelRunClientRequestId(run)"><dt>本地请求 ID</dt><dd><code>{{ modelRunClientRequestId(run) }}</code>（本地生成，不能证明服务端已收到或完成）</dd></div>
                        <div v-if="run.artifact_ids.length"><dt>关联产物 ID</dt><dd><code>{{ run.artifact_ids.join('、') }}</code></dd></div>
                        <div v-if="run.error_code"><dt>错误分类</dt><dd><code>{{ run.error_code }}</code></dd></div>
                        <div><dt>请求时间</dt><dd>{{ formatDate(run.created_at) }}</dd></div>
                        <div v-if="run.finished_at"><dt>结束时间</dt><dd>{{ formatDate(run.finished_at) }}</dd></div>
                      </dl>
                    </details>
                  </li>
                </ul>
              </details>
            </div>
          </details>
        </div>
      </section>

      <div v-if="actionError" class="info-box form-error" role="alert">{{ actionError }}</div>
      <p v-if="taskFolderMessage" class="helper" role="status">{{ taskFolderMessage }}</p>
          <div class="detail-tabs" role="tablist" aria-label="任务内容分类">
            <button
              v-for="tab in detailTabs"
              :id="`detail-tab-${tab.id}`"
              :key="tab.id"
              role="tab"
              type="button"
              :aria-selected="activeDetailTab === tab.id"
              :aria-controls="`detail-panel-${tab.id}`"
              :tabindex="activeDetailTab === tab.id ? 0 : -1"
              @click="selectDetailTab(tab.id)"
              @keydown="handleDetailTabKeydown($event, tab.id)"
            >{{ tab.label }}</button>
          </div>

          <section id="detail-panel-files" v-show="activeDetailTab === 'files'" class="panel panel-pad detail-tab-panel" role="tabpanel" aria-labelledby="detail-tab-files" tabindex="0">
            <div class="panel-head">
              <div><h2>任务产物</h2><p>仅显示本次任务已登记的文件，可直接打开或定位到所在目录。</p></div>
            </div>
            <ArtifactViewer :artifacts="detail.artifacts" :steps="detail.task.steps" @edit="editArtifact" />
            <StructureAnalysis :task-id="detail.task.id" :artifacts="detail.artifacts" :task-status="detail.task.status" @updated="loadTask(false)" />
          </section>

          <div id="detail-panel-proof" v-show="activeDetailTab === 'proof'" class="detail-tab-stack" role="tabpanel" aria-labelledby="detail-tab-proof" tabindex="0">
            <section class="panel panel-pad" aria-labelledby="transcript-edit-title">
              <div class="panel-head">
                <div><h2 id="transcript-edit-title">转写与画面校对</h2></div>
                <button class="button button-secondary button-small" type="button"
                  :disabled="!canReconcileTranscript || transcriptReconcileBusy || textPreviewBusy || textSaveBusy"
                  :title="transcriptReconcileUnavailableReason || '使用本任务已有的 ASR 与 OCR 结果生成新的校对草稿，不会重新识别。'"
                  @click="regenerateTranscriptDraft">
                  {{ transcriptReconcileBusy ? '正在重新校对…' : '重新校对' }}
                </button>
              </div>
              <p v-if="transcriptReconcileUnavailableReason" class="helper" role="status">{{ transcriptReconcileUnavailableReason }}</p>
              <p v-if="transcriptReconcileMessage" class="helper" role="status">{{ transcriptReconcileMessage }}</p>
              <template v-if="editableTextArtifacts.length">
                <label class="form-label" for="editable-text-artifact">选择稿件</label>
                <select id="editable-text-artifact" v-model="editableArtifactId" class="select-control" :disabled="textPreviewBusy || textSaveBusy" @change="handleTextArtifactChange">
                  <option v-for="artifact in proofingTextOptions" :key="artifact.id" :value="artifact.id">
                    {{ textArtifactLabel(artifact) }}
                  </option>
                </select>
                <p class="helper">只列出人工校对稿、最新 AI 校对稿和原始转写；旧版本可在“产物”页的历史版本中查看。</p>
                <div class="button-row text-copy-row">
                  <button class="button button-secondary button-small" type="button" :disabled="textPreviewBusy || !editedText.trim()" @click="copySelectedText">{{ textPreviewBusy ? '正在载入…' : '复制文本' }}</button>
                  <button v-if="reviewCopyEditorActive" class="button button-secondary button-small" type="button"
                    :disabled="transcriptComparisonBusy || textPreviewBusy"
                    aria-haspopup="dialog"
                    @click="openTranscriptComparison">
                    {{ transcriptComparisonBusy ? '正在比对…' : `查看差异${transcriptComparison ? ` · ${transcriptComparisonChanges.length} 处` : ''}` }}
                  </button>
                  <p v-if="textCopyMessage" class="helper" role="status">{{ textCopyMessage }}</p>
                </div>
                <el-dialog
                  v-model="transcriptComparisonOpen"
                  class="transcript-comparison-dialog"
                  title="ASR 原稿与校对稿差异"
                  width="min(1080px, calc(100vw - 32px))"
                  :teleported="false"
                  aria-label="ASR 原稿与校对稿差异"
                >
                  <div class="transcript-comparison-panel">
                    <div v-if="transcriptComparisonBusy" class="helper" role="status">正在载入 ASR 原稿和差异内容…</div>
                    <div v-else-if="transcriptComparisonMessage" class="info-box form-error" role="alert">{{ transcriptComparisonMessage }}</div>
                    <template v-else-if="transcriptComparison">
                      <p class="transcript-comparison-summary">共 {{ transcriptComparisonChanges.length }} 处文字差异</p>
                      <div v-if="!transcriptComparisonChanges.length" class="transcript-comparison-empty">ASR 原稿与当前校对稿正文一致，没有发现文字变化。</div>
                      <div v-else class="transcript-diff-table-wrap">
                        <table class="transcript-diff-table" aria-label="ASR 原稿与当前校对稿差异清单">
                          <colgroup>
                            <col class="transcript-diff-col-time" />
                            <col />
                            <col />
                            <col class="transcript-diff-col-action" />
                          </colgroup>
                          <thead>
                            <tr>
                              <th scope="col">时间</th>
                              <th scope="col">原始 ASR</th>
                              <th scope="col">当前校对稿</th>
                              <th scope="col">操作</th>
                            </tr>
                          </thead>
                          <tbody>
                            <tr v-for="change in transcriptComparisonChanges" :key="change.id">
                              <td class="transcript-diff-time">{{ transcriptTimeLabel(change.startSeconds, change.endSeconds) }}</td>
                              <td class="transcript-diff-value transcript-diff-original">
                                <span>{{ change.commonPrefix }}</span><del v-if="change.removedText">{{ change.removedText }}</del><span v-else class="transcript-diff-empty">（无）</span><span>{{ change.commonSuffix }}</span>
                              </td>
                              <td class="transcript-diff-value transcript-diff-current">
                                <span>{{ change.commonPrefix }}</span><ins v-if="change.insertedText">{{ change.insertedText }}</ins><span v-else class="transcript-diff-empty">（删除）</span><span>{{ change.commonSuffix }}</span>
                              </td>
                              <td class="transcript-diff-action">
                                <button class="button button-secondary button-small" type="button"
                                  :disabled="textSaveBusy || change.currentStartOffset === null || change.currentEndOffset === null"
                                  title="将这处校对恢复为原始 ASR 文本；不会自动保存"
                                  aria-label="恢复为原始 ASR 文本"
                                  @click="restoreTranscriptChange(change)">恢复</button>
                              </td>
                            </tr>
                          </tbody>
                        </table>
                      </div>
                      <p v-if="transcriptUndoMessage" class="helper transcript-undo-message" role="status">{{ transcriptUndoMessage }}</p>
                      <details v-if="transcriptComparison.ocr_result_artifact_id" class="transcript-full-ocr" @toggle="loadFullOcrEvidence">
                        <summary>查看完整 OCR 结果</summary>
                        <p v-if="fullOcrEvidenceBusy" class="helper" role="status">正在载入 OCR 结果…</p>
                        <p v-if="fullOcrEvidenceMessage" class="helper" role="status">{{ fullOcrEvidenceMessage }}</p>
                        <pre v-if="fullOcrEvidenceContent" class="transcript-full-ocr-content">{{ fullOcrEvidenceContent }}</pre>
                      </details>
                    </template>
                  </div>
                </el-dialog>
                <div v-if="selectedEditableTextArtifact && textPreviewBusy" class="info-box" role="status">正在读取所选版本…</div>
                <template v-if="selectedEditableTextArtifact && !textPreviewBusy">
                  <section class="proof-body" aria-label="校对正文">
                    <div class="proof-body-head">
                      <div class="left">
                        <h3>校对正文</h3>
                        <span v-if="proofViewMode === 'edit'" class="mode-chip edit">编辑中</span>
                        <span v-else class="mode-chip preview">只读预览</span>
                      </div>
                      <div class="proof-body-actions">
                        <button v-if="proofViewMode === 'preview' && !selectedVaultNotePath" class="button button-small" type="button"
                          :disabled="vaultImportBusy"
                          title="将当前校对稿一键写入知识库；文件名自动取素材标题，已有同名不同内容的文件不会被覆盖。"
                          @click="importToVault">
                          {{ vaultImportBusy ? '正在导入…' : '导入到知识库' }}
                        </button>
                        <button v-if="proofViewMode === 'preview'" class="button button-secondary button-small" type="button" :disabled="vaultImportBusy" @click="beginTextEdit">编辑</button>
                        <button v-else class="button button-secondary button-small" type="button" :disabled="textSaveBusy" @click="cancelTextEdit">取消编辑</button>
                      </div>
                    </div>
                    <template v-if="proofViewMode === 'preview'">
                      <MarkdownPreview class="proof-preview" :content="textEditSnapshot || '当前版本没有正文。'" aria-label="校对正文预览" />
                      <div class="proof-foot">
                        <span>{{ proofPreviewStats }}</span>
                        <span v-if="selectedVaultNotePath">已入库 · {{ selectedVaultNotePath }}</span>
                        <span v-else>导入知识库会生成带 frontmatter 的 Markdown 文件</span>
                      </div>
                    </template>
                    <MarkdownTextEditor v-else v-model="editedText" :disabled="textSaveBusy" />
                    <div v-if="proofViewMode === 'edit'" class="text-editor-save-bar">
                      <div class="text-editor-save-copy">
                        <button class="button button-secondary button-small" type="button" :disabled="textSaveBusy || textPreviewBusy" @click="cancelTextEdit">取消编辑</button>
                        <p class="helper">保存会生成新的校对版本，不会覆盖原始转写或 OCR 文件。</p>
                        <p v-if="textSaveMessage" class="helper" role="status">{{ textSaveMessage }}</p>
                      </div>
                      <button class="button button-small" type="button" :disabled="!textHasUnsavedChanges || textSaveBusy || textPreviewBusy" @click="saveTextRevision">
                        {{ textSaveBusy ? '正在保存…' : '保存' }}
                      </button>
                    </div>
                  </section>
                  <div v-if="proofViewMode === 'preview' && selectedVaultNotePath" class="vault-import-actions">
                    <div class="button-row vault-import-row">
                      <span v-if="selectedVaultLibraryName" class="status-badge">{{ selectedVaultLibraryName }}</span>
                      <button class="button button-secondary button-small" type="button" :disabled="vaultImportBusy" @click="openVaultNote(false)">打开知识库文件</button>
                      <button class="button button-secondary button-small" type="button" :disabled="vaultImportBusy" @click="openVaultNote(true)">打开所在目录</button>
                    </div>
                    <div class="button-row vault-import-row">
                      <button class="button button-secondary button-small" type="button" :disabled="vaultImportBusy"
                        title="用当前版本内容覆盖此前导入的知识库文件；若文件在校后被外部修改过，将不会覆盖。"
                        @click="importToVault">
                        {{ vaultImportBusy ? '正在更新…' : '更新知识库文件' }}
                      </button>
                      <p class="helper-inline">已入库后再次点击 = 用当前版本内容覆盖同一文件。</p>
                    </div>
                  </div>
                  <p v-if="vaultImportMessage" class="helper" role="status">{{ vaultImportMessage }}</p>
                </template>
                <section v-if="mergedCommentFeedback && !textPreviewBusy" class="info-box merged-comment-feedback" aria-label="已合并的评论反馈">
                  <div class="merged-comment-feedback-heading">
                    <h3>已合并的评论反馈</h3>
                    <p>保存在当前转写稿末尾，后续稿件改写会读取这部分参考。</p>
                  </div>
                  <MarkdownPreview class="merged-comment-feedback-preview" :content="mergedCommentFeedback" />
                </section>
              </template>
              <div v-else class="empty-state empty-state-compact" role="status"><h3>暂无转写或 OCR 文本</h3><p>任务生成相关产物后，可在这里预览和校对。</p></div>
              <button class="text-button" type="button" @click="selectDetailTab('files')">按需分析内容结构 →</button>
              <div v-if="reviewedTranscriptArtifacts.length" class="video-notes-action">
                <label class="form-label" for="reviewed-transcript-artifact">生成资料所用的人工校对版本</label>
                <select id="reviewed-transcript-artifact" v-model="selectedReviewedTranscriptId" class="select-control">
                  <option v-for="artifact in reviewedTranscriptArtifacts" :key="artifact.id" :value="artifact.id">校对版本 · v{{ artifact.version }} · {{ formatDate(artifact.created_at) }}</option>
                </select>
                <p class="helper">在本机合并来源信息、人工校对文案、OCR 证据和已归档评论；生成新版本，不覆盖已有资料。</p>
                <button class="button button-secondary button-small" type="button" :disabled="videoNotesBusy || !selectedReviewedTranscriptId" @click="createVideoNotes">
                  {{ videoNotesBusy ? '正在生成本地资料…' : '生成视频资料.md' }}
                </button>
                <p v-if="videoNotesMessage" class="helper" role="status">{{ videoNotesMessage }}</p>
              </div>
            </section>

            <section v-if="pendingOcrStep" class="panel panel-pad" aria-labelledby="ocr-resume-title">
              <div class="panel-head"><div><h2 id="ocr-resume-title">继续 OCR 识别</h2><p>已生成的关键帧将发送给当前配置的云端图像模型，可能产生费用。</p></div></div>
              <button class="button" type="button" :disabled="actionBusy" @click="retryStep(pendingOcrStep.id)">
                {{ actionBusy ? '正在提交…' : '继续识别' }}
              </button>
            </section>

            <VaultLibraryDialog
              :open="vaultImportDialogOpen"
              :libraries="vaultImportLibraries"
              hint="这份转写稿导入后将写入所选目录；文件名自动取素材标题，已有同名不同内容的文件不会被覆盖。"
              confirm-label="导入"
              @confirm="confirmImportLibrary"
              @cancel="cancelImportLibrary"
            />
          </div>

          <div id="detail-panel-comments" v-show="activeDetailTab === 'comments'" class="detail-tab-stack" role="tabpanel" aria-labelledby="detail-tab-comments" tabindex="0">
            <CommentInsights v-if="detail.task.steps.some((step) => step.kind === 'comments') || hasCommentAnalysis" :task-id="detail.task.id" :transcript-artifact-id="scriptTranscriptSource?.id ?? ''" :source-url="commentSourceUrl" :active="activeDetailTab === 'comments'" :has-analysis="hasCommentAnalysis" :analysis-revision="commentAnalysisRevision" :analysis-step="commentAnalysisStep" :clock-now="taskDurationNow" :task-status="detail.task.status" :text-ai-execution="detail.text_ai_execution" :collected-count="collectedCommentCount" :comment-state="commentState" :busy="actionBusy" @update:selected-comment-ids="selectedCommentIds = $event" @merged="loadTask(false)" @start-analysis="startCommentAnalysis" @retry-analysis="retryStep" @open-scripts="activeDetailTab = 'scripts'">
              <template #raw-comments="{ active }"><CommentList :key="commentBrowserRefreshKey" :task-id="detail.task.id" :active="active" @update:state="commentState = $event" /></template>
            </CommentInsights>
            <section v-if="!detail.task.steps.some((step) => step.kind === 'comments') && !detail.artifacts.some((artifact) => artifact.kind === 'comment_analysis_json')" class="panel panel-pad" role="status">
              <h2>本次任务没有采集评论</h2><p class="helper">创建任务时选择评论采集后，评论和精选结果会显示在这里。</p>
            </section>
          </div>

          <div id="detail-panel-scripts" v-show="activeDetailTab === 'scripts'" class="detail-tab-stack" role="tabpanel" aria-labelledby="detail-tab-scripts" tabindex="0">
            <ScriptEditor ref="scriptEditor" :task-id="detail.task.id" :artifacts="detail.artifacts" :text-ai-execution="detail.text_ai_execution" :selected-comment-ids="selectedCommentIds" :can-regenerate="canRegenerateScripts" :regeneration-unavailable-reason="scriptRegenerationUnavailableReason" :regeneration-target="scriptRegenerationTarget" @updated="loadTask(false)" />
            <section v-if="!detail.artifacts.some((artifact) => ['script', 'script_revision', 'final_script'].includes(artifact.kind)) && !detail.task.steps.some((step) => step.kind === 'generate_scripts')" class="panel panel-pad" role="status">
              <h2>暂无稿件</h2><p class="helper">口播稿生成后会在这里预览和编辑；有可用转写稿时，可从右侧重新生成。</p>
            </section>
          </div>

          <div id="detail-panel-knowledge" v-show="activeDetailTab === 'knowledge'" class="detail-tab-stack" role="tabpanel" aria-labelledby="detail-tab-knowledge" tabindex="0">
            <KnowledgeCardReview ref="knowledgeEditor" :artifacts="detail.artifacts" @updated="loadTask(false)" />
            <section v-if="vaultArtifacts.length" class="panel panel-pad vault-write-panel" aria-labelledby="vault-write-title">
              <div class="panel-head"><div><h2 id="vault-write-title">写入知识库</h2><p>从定稿口播稿中选择；先预览内容，再确认写入。</p></div></div>
              <div class="field-row">
                <label class="settings-field"><span class="form-label">选择要写入的产物</span><select v-model="selectedVaultArtifact" class="select-control" @change="vaultPreview = null"><option v-for="artifact in vaultArtifacts" :key="artifact.id" :value="artifact.id">{{ artifact.name }} · 定稿</option></select></label>
                <label v-if="vaultLibraries.length > 1" class="settings-field"><span class="form-label">目标知识库</span><select v-model="vaultLibraryName" class="select-control" @change="handleVaultLibraryChange"><option v-for="library in vaultLibraries" :key="library.name" :value="library.name" :title="library.directory">{{ library.name }}</option></select></label>
                <label class="settings-field"><span class="form-label">输出目录内的相对路径</span><input v-model="vaultTargetPath" class="input" type="text" maxlength="1024" placeholder="定稿/标题.md" @input="vaultPreview = null" /></label>
              </div>
              <div class="panel-foot"><span class="helper">仅接受 `.md`；已有不同内容的文件不会被覆盖。</span><button class="button button-secondary button-small" type="button" :disabled="vaultBusy || !selectedVaultArtifact || !vaultTargetPath.trim()" @click="previewVaultArtifact">{{ vaultBusy ? '正在准备…' : '预览写入内容' }}</button></div>
              <div v-if="vaultMessage" class="info-box" role="status">{{ vaultMessage }}</div>
              <div v-if="vaultPreview" class="vault-preview">
                <div class="scope-tags"><span>{{ vaultPreview.exists ? '目标已存在' : '将新建文件' }}</span><span>{{ vaultPreview.target_path }}</span><span>SHA-256 {{ vaultPreview.proposed_sha256.slice(0, 12) }}</span></div>
                <pre>{{ vaultPreview.content }}</pre>
                <div class="panel-foot"><button v-if="vaultPreview.conflict && vaultPreview.suggested_path" class="button button-secondary button-small" type="button" :disabled="vaultBusy" @click="useSuggestedVaultPath">另存为 {{ vaultPreview.suggested_path }}</button><button v-else class="button button-small" type="button" :disabled="vaultBusy || vaultPreview.conflict" @click="saveVaultArtifact">{{ vaultPreview.exists ? '确认（无需修改）' : '确认新建到知识库' }}</button></div>
              </div>
            </section>
            <section v-if="!detail.artifacts.some((artifact) => ['knowledge_card', 'knowledge_card_revision', 'knowledge_card_approved'].includes(artifact.kind))" class="panel panel-pad" role="status">
              <h2>{{ detail.task.steps.some((step) => step.kind === 'knowledge_cards') ? '知识卡尚未生成' : '暂无知识卡' }}</h2><p class="helper">知识卡生成后会在这里单独审核和编辑；如步骤正在运行或遇到问题，可查看上方的运行记录。</p>
            </section>
          </div>
        </div>

        <aside class="detail-aside" aria-label="稿件操作、作品信息与归档">
          <section v-show="activeDetailTab === 'scripts'" class="panel aside-card continue-creation-card" aria-labelledby="continue-creation-title">
            <div class="aside-head"><div><h2 id="continue-creation-title">继续创作</h2><p>基于已审核定稿继续处理。</p></div></div>
            <section v-if="finalizedScriptArtifacts.length" class="article-generation-panel" aria-labelledby="article-generation-title">
              <div class="article-generation-heading"><div><h3 id="article-generation-title">生成博文</h3><p>从定稿创建文章草稿，之后可继续编辑。</p></div><RouterLink class="text-button" to="/articles">文章管理 →</RouterLink></div>
              <p v-if="articleGenerationError" class="info-box form-error" role="alert">{{ articleGenerationError }}</p>
              <ul class="article-generation-list">
                <li v-for="artifact in finalizedScriptArtifacts" :key="artifact.id">
                  <div><strong>{{ typeof artifact.metadata.title === 'string' ? artifact.metadata.title : artifact.name }}</strong><span>人工审核定稿 · v{{ artifact.version }}</span></div>
                  <button class="button button-small" type="button" :disabled="!!articleGenerationBusyId" @click="createArticleFromScriptArtifact(artifact)">{{ articleGenerationBusyId === artifact.id ? '正在生成…' : '生成博文' }}</button>
                </li>
              </ul>
            </section>
            <p v-else class="helper">审核稿件并设为定稿后，可从这里生成博文。</p>
            <div ref="scriptRegenerationTarget" class="script-regeneration-dock"></div>
            <div class="aside-next-step"><span>写入知识库</span><button class="text-button" type="button" @click="activeDetailTab = 'knowledge'">去知识卡页签预览 →</button></div>
            <p class="continue-creation-cost">模型费用未知。生成前会再次确认本次使用的材料。</p>
          </section>
          <section class="panel aside-card">
            <div class="aside-head"><div><h2>作品信息与归档</h2><p>来源信息和本机保存位置。</p></div></div>
            <dl class="meta-list">
              <div class="meta-row"><dt>来源</dt><dd>{{ detail.asset.source_kind === 'file' ? '本地媒体' : platformLabel(detail.asset.platform) }}</dd></div>
              <div v-if="originalVideoUrl" class="meta-row"><dt>原视频</dt><dd><a class="text-button" :href="originalVideoUrl" target="_blank" rel="noopener noreferrer">打开原视频 ↗</a></dd></div>
              <div class="meta-row"><dt>作者</dt><dd>{{ videoAuthor }}</dd></div>
              <div class="meta-row"><dt>发布时间</dt><dd>{{ videoPublishedAt }}</dd></div>
              <div class="meta-row"><dt>时长</dt><dd>{{ videoDuration }}</dd></div>
              <div class="meta-row"><dt>分辨率</dt><dd>{{ videoResolution }}</dd></div>
              <div class="meta-row"><dt>归档位置</dt><dd>{{ archivePathLabel(detail.asset.archive_relative_path) }}</dd></div>
              <div class="meta-row"><dt>归档时间</dt><dd>{{ formatDate(detail.asset.archived_at) }}</dd></div>
            </dl>
            <button class="button button-secondary button-small detail-folder-button" type="button" :disabled="!canOpenTaskFolder || taskFolderBusy" @click="openTaskFolder">{{ taskFolderBusy ? '正在打开…' : '打开任务目录' }}</button>
            <RouterLink class="text-button" :to="{ name: 'settings', query: { tab: 'folders' } }">查看目录设置 →</RouterLink>
            <div v-if="pendingOcrStep || failedStep" class="detail-pending-group">
              <div class="aside-head"><div><h2>待处理事项</h2></div></div>
              <div v-if="pendingOcrStep" class="detail-pending-item">
                <strong>OCR 等待继续</strong><span>继续后将使用当前云端图像模型识别已生成的关键帧。</span>
                <button class="text-button" type="button" :disabled="actionBusy" @click="retryStep(pendingOcrStep.id)">继续识别 →</button>
              </div>
              <div v-else-if="failedStep" class="detail-pending-item">
                <strong>{{ stepLabels[failedStep.kind] ?? failedStep.kind }}需要处理</strong><span>{{ failedStep.message || '查看步骤记录了解停止原因。' }}</span>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* —— 排版系统 v2 试点:共享类在本页(含子组件)的覆盖(全量落地时上移)—— */
.page-heading h1 { font-size: var(--fs-title-2xl); font-weight: var(--fw-semibold); line-height: var(--lh-tight); letter-spacing: -.01em; }
.detail-page-heading > .detail-heading-copy { min-width: 0; flex: 1 1 auto; }
.detail-title-row { display: flex; align-items: flex-start; gap: 8px; min-width: 0; }
.detail-page-heading .asset-detail-title { min-width: 0; flex: 1 1 auto; margin: 0; color: var(--text-primary); overflow-wrap: anywhere; }
.detail-page-heading .asset-detail-title.is-collapsed { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.detail-title-toggle, .detail-description-toggle { flex: 0 0 auto; font-size: var(--fs-body-sm); }
.detail-description-row { display: flex; align-items: flex-end; gap: 8px; min-width: 0; margin-top: 5px; }
.detail-page-heading .detail-description { min-width: 0; flex: 1 1 auto; margin: 0; color: var(--text-tertiary); font-size: var(--fs-body-sm); line-height: var(--lh-base); overflow-wrap: anywhere; }
.detail-page-heading .detail-description.is-collapsed { display: -webkit-box; overflow: hidden; -webkit-box-orient: vertical; -webkit-line-clamp: 2; }
.task-progress-state-heading { display: flex; min-width: 0; align-items: baseline; flex-wrap: wrap; gap: 4px 12px; }
.task-progress-segment.is-partial > span { background: var(--warning); }
.task-progress-state-duration { color: var(--text-tertiary); font-size: var(--fs-body-sm); font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.page-heading .lead { color: var(--text-tertiary); font-size: var(--fs-body); }
.panel-head h2 { font-size: var(--fs-title-xl); font-weight: var(--fw-semibold); line-height: var(--lh-tight); }
.panel-head p { margin: 4px 0 0; color: var(--text-tertiary); font-size: var(--fs-body-sm); }
.aside-card h2 { font-size: var(--fs-title-lg); font-weight: var(--fw-semibold); }
/* —— 校对正文 · 预览/编辑两态卡片（设计稿 19） —— */
.proof-body { margin-top: 1rem; border: 1px solid var(--line); border-radius: var(--radius); background: var(--paper); overflow: hidden; }
.proof-body-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 14px; border-bottom: 1px solid var(--line); background: var(--paper-2); }
.proof-body-head .left { display: flex; align-items: center; gap: 10px; min-width: 0; }
.proof-body-head h3 { margin: 0; color: var(--text-primary); font-size: var(--fs-title-md); font-weight: var(--fw-semibold); }
.proof-body-actions { display: flex; align-items: center; gap: 8px; flex: 0 0 auto; }
.mode-chip { flex: 0 0 auto; padding: 2px 9px; border-radius: 999px; color: var(--text-tertiary); background: #eef0f3; font-size: var(--fs-caption); font-weight: var(--fw-medium); }
.mode-chip.edit { color: var(--pine-2); background: var(--pine-soft); }
.proof-preview { min-width: 0; max-height: 430px; overflow: auto; padding: 16px 18px 18px; }
.proof-preview :deep(p) { margin: 0 0 10px; color: var(--text-primary); font-size: var(--fs-body); line-height: 1.85; }
.proof-preview :deep(p:last-child) { margin-bottom: 0; }
.proof-foot { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 14px; border-top: 1px solid var(--line); background: var(--paper-2); color: var(--text-tertiary); font-size: var(--fs-caption); overflow-wrap: anywhere; }
.vault-import-actions { display: grid; gap: 8px; margin-top: 12px; }
.vault-import-row { margin-top: 0; }
.vault-import-row .helper-inline { margin: 0; }
.merged-comment-feedback { display: grid; min-width: 0; gap: .75rem; margin-top: 1rem; }
.merged-comment-feedback-heading h3 { margin: 0; color: var(--text-primary); font-size: var(--fs-title-md); font-weight: var(--fw-semibold); }
.merged-comment-feedback-heading p { margin: .25rem 0 0; color: var(--text-secondary); font-size: var(--fs-body-sm); }
.merged-comment-feedback-preview { min-width: 0; max-height: 24rem; overflow: auto; }
.merged-comment-feedback-preview :deep(table) { width: 100%; table-layout: fixed; border-collapse: collapse; }
.merged-comment-feedback-preview :deep(th), .merged-comment-feedback-preview :deep(td) { padding: .5rem; border: 1px solid var(--line); text-align: left; vertical-align: top; overflow-wrap: anywhere; }
.merged-comment-feedback-preview :deep(th:first-child), .merged-comment-feedback-preview :deep(td:first-child) { width: 3.5rem; }
.merged-comment-feedback-preview :deep(th:nth-child(2)), .merged-comment-feedback-preview :deep(td:nth-child(2)) { width: 5rem; }
.asset-detail-page :deep(.form-label) { color: var(--text-primary); font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); }
.asset-detail-page :deep(.helper) { color: var(--text-tertiary); font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.asset-detail-page :deep(.info-box) { font-size: var(--fs-body); line-height: var(--lh-base); }
.asset-detail-page :deep(.status-badge) { min-height: 24px; padding: 0 10px; font-size: var(--fs-caption); font-weight: var(--fw-medium); }
.asset-detail-page :deep(.empty-state h3) { color: var(--text-primary); font-size: var(--fs-title-md); font-weight: var(--fw-semibold); }
.asset-detail-page :deep(.empty-state p) { color: var(--text-tertiary); font-size: var(--fs-body-sm); }
.asset-detail-page :deep(.transcript-comparison-dialog) { max-height: 90dvh; overflow: hidden; border-radius: 12px; }
.asset-detail-page :deep(.transcript-comparison-dialog .el-dialog__header) { margin: 0; padding: 16px 20px 13px; border-bottom: 1px solid var(--line); }
.asset-detail-page :deep(.transcript-comparison-dialog .el-dialog__title) { color: var(--text-primary); font-size: var(--fs-title-lg); font-weight: var(--fw-semibold); }
.asset-detail-page :deep(.transcript-comparison-dialog .el-dialog__body) { max-height: calc(90dvh - 66px); overflow: auto; padding: 16px 20px 20px; color: var(--text-primary); }
.scope-tags { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; color: var(--text-tertiary); font-size: var(--fs-caption); }
.detail-empty { color: var(--text-tertiary); font-size: var(--fs-body-sm); }

.continue-creation-card .aside-head { margin-bottom: 0; }
.article-generation-panel { display: grid; gap: 9px; }
.article-generation-heading { display: flex; align-items: flex-start; justify-content: space-between; gap: 8px; }
.article-generation-heading h3 { margin: 0; color: var(--text-primary); font-size: var(--fs-body); font-weight: var(--fw-semibold); }
.article-generation-heading p { margin: 4px 0 0; color: var(--text-tertiary); font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.article-generation-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.article-generation-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 9px; border: 1px solid var(--line); border-radius: 6px; }
.article-generation-list li > div { display: grid; flex: 1 1 auto; gap: 4px; min-width: 0; }
.article-generation-list strong { color: var(--text-primary); font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); overflow-wrap: anywhere; }
.article-generation-list span { color: var(--text-tertiary); font-size: var(--fs-caption); }
.script-regeneration-dock { min-width: 0; }
.aside-next-step { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding-top: 10px; border-top: 1px solid var(--line); }
.aside-next-step > span { color: var(--text-secondary); font-size: var(--fs-body-sm); }
.aside-next-step .text-button { min-height: 30px; font-size: var(--fs-body-sm); }
.continue-creation-cost { margin: 0; padding: 8px 9px; border: 1px solid var(--warning-soft); border-radius: 6px; color: var(--warning); background: var(--warning-soft); font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.detail-pending-group { display: grid; gap: 9px; margin-top: 1px; padding-top: 12px; border-top: 1px solid var(--line); }
.detail-pending-group .aside-head { margin: 0; }
.detail-pending-group .aside-head h2 { font-size: var(--fs-title-md); }
.detail-pending-group .detail-pending-item { border-radius: 6px; }
@media (max-width: 600px) {
  .asset-detail-page :deep(.transcript-comparison-dialog) { width: calc(100vw - 18px); max-height: 94dvh; }
  .asset-detail-page :deep(.transcript-comparison-dialog .el-dialog__header) { padding: 14px 14px 11px; }
  .asset-detail-page :deep(.transcript-comparison-dialog .el-dialog__body) { max-height: calc(94dvh - 60px); padding: 12px 14px 16px; }
  .article-generation-heading { flex-direction: column; }
  .article-generation-list li { align-items: flex-start; flex-direction: column; }
}
</style>
