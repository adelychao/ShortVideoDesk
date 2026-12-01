<script setup lang="ts">
// zhw 2026-11-27 10:12:30 系统设置重构为「分组侧栏」布局（设计稿 32 方案 A）：
// 左侧分组菜单 + 右侧独立设置页；保存只提交当前页字段（以已保存配置为基线合并），
// 其他设置页的未保存草稿保留在本地响应式状态中，不随跨页保存提交。
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElAlert, ElButton, ElCheckbox, ElCollapse, ElCollapseItem, ElConfigProvider, ElEmpty, ElIcon, ElInput, ElInputNumber, ElMenu, ElMenuItem, ElMenuItemGroup, ElOption, ElOptionGroup, ElSelect, ElSwitch, ElTag } from 'element-plus'
import { ChatDotRound, CircleCheck, Cloudy, Delete, Document, EditPen, Folder, Microphone, Monitor, Picture } from '@element-plus/icons-vue'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/checkbox/style/css'
import 'element-plus/es/components/collapse/style/css'
import 'element-plus/es/components/collapse-item/style/css'
import 'element-plus/es/components/input/style/css'
import 'element-plus/es/components/input-number/style/css'
import 'element-plus/es/components/menu/style/css'
import 'element-plus/es/components/menu-item/style/css'
import 'element-plus/es/components/menu-item-group/style/css'
import 'element-plus/es/components/icon/style/css'
import 'element-plus/es/components/empty/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/option-group/style/css'
import 'element-plus/es/components/tag/style/css'
import { ApiError, api } from '../api/client'
import PlatformLogo from '../components/PlatformLogo.vue'
import type { AppSettings, DiagnosticResult, ModelProfile, ModelProviderOption, ObsidianOutputDirectory, ScriptStyleTemplate } from '../api/types'
import { useConfigStore } from '../stores/config'
import DiagnosticsPanel from '../components/DiagnosticsPanel.vue'
import LocalAsrSettings from '../components/LocalAsrSettings.vue'
import ModelProfilesPanel from '../components/ModelProfilesPanel.vue'
import LocalDoubaoAccountPanel from '../components/LocalDoubaoAccountPanel.vue'
import CommentAnalysisOptionsForm from '../components/CommentAnalysisOptionsForm.vue'
import { defaultCommentAnalysisOptions, validateCommentAnalysisOptions } from '../commentAnalysisOptions'

function emptySettings(): AppSettings {
  return {
    comment_analysis_options: defaultCommentAnalysisOptions(),
    archive_root: null,
    obsidian_reference_root: null,
    obsidian_output_root: null,
    obsidian_output_directories: [],
    model_provider: 'zhipu',
    model_id: 'glm-5.3-flash',
    doubao_cli_model_id: null,
    asr_model_id: 'glm-asr-2512',
    model_base_url: null,
    vector_search_enabled: false,
    local_asr_device: 'auto',
    knowledge_card_prompt: '',
    script_style_templates: [],
    video_publish_auto_cleanup_enabled: true,
    video_publish_retention_days: 15,
    video_publish_cover_root: null,
    article_image_root: null,
  }
}

const settings = reactive<AppSettings>(emptySettings())
// 已保存配置基线：跨页保存时用基线补齐其他页字段，避免未保存草稿被误提交。
const savedSettings = ref<AppSettings>(emptySettings())
const route = useRoute()
const router = useRouter()

type SettingsTab = 'folders' | 'models' | 'asr' | 'agents' | 'images' | 'cleanup' | 'knowledge' | 'script-styles' | 'comments' | 'checks'
const settingsGroups: Array<{ id: string; title: string; items: Array<{ id: SettingsTab; label: string; icon: typeof Cloudy }> }> = [
  {
    id: 'storage',
    title: '存储与目录',
    items: [
      { id: 'folders', label: '目录与知识库', icon: Folder },
      { id: 'images', label: '图片保存目录', icon: Picture },
      { id: 'cleanup', label: '发布文件清理', icon: Delete },
    ],
  },
  {
    id: 'ai',
    title: 'AI 与转写',
    items: [
      { id: 'models', label: '云端模型', icon: Cloudy },
      { id: 'asr', label: '语音转写', icon: Microphone },
      { id: 'agents', label: '本机 AI 智能体', icon: Monitor },
    ],
  },
  {
    id: 'creative',
    title: '创作与分析',
    items: [
      { id: 'knowledge', label: '知识卡提示词', icon: Document },
      { id: 'script-styles', label: '口播稿风格', icon: EditPen },
      { id: 'comments', label: '评论分析', icon: ChatDotRound },
    ],
  },
  {
    id: 'maintain',
    title: '维护',
    items: [{ id: 'checks', label: '运行检查', icon: CircleCheck }],
  },
]
const settingsTabs = settingsGroups.flatMap((group) => group.items.map((item) => item.id))
const tabLabels: Record<SettingsTab, string> = Object.fromEntries(
  settingsGroups.flatMap((group) => group.items.map((item) => [item.id, item.label])),
) as Record<SettingsTab, string>
// 旧链接兼容：?tab=other 原为「其他设置」，现指向「图片保存目录」；?tab=models 继续指向「云端模型」。
const legacyTabAliases: Record<string, SettingsTab> = { other: 'images' }

function normalizeTab(value: unknown): SettingsTab | null {
  if (typeof value !== 'string') return null
  if (settingsTabs.includes(value as SettingsTab)) return value as SettingsTab
  return legacyTabAliases[value] ?? null
}

const activeTab = ref<SettingsTab>(normalizeTab(route.query.tab) ?? 'folders')
const activeTabLabel = computed(() => tabLabels[activeTab.value])
const overview = useConfigStore()
const defaultKnowledgeCardPrompt = ref('')
const modelProviders = ref<ModelProviderOption[]>([])
const providerCatalogAvailable = ref(true)
const diagnostics = ref<DiagnosticResult[]>([])
const directoryConflicts = ref<Array<{ code: string; message: string }>>([])
const diagnosticsLoading = ref(false)
const diagnosticsError = ref('')
const loading = ref(true)
const settingsLoadError = ref('')
const saving = ref(false)
const formError = ref('')
const saveReminder = ref('')
const saveFieldErrors = reactive({ archive_root: '' })
const saveMessage = ref('')
const referencePaths = ref('')
const referenceNotes = ref<Array<{ relative_path: string; title: string; content: string; sha256: string }>>([])
const referenceMessage = ref('')
const readingReferences = ref(false)
const activeScriptStyleId = ref('')
const styleReferenceCheckMessage = ref('')
const checkedStyleReferencePaths = ref<string[]>([])
const checkingStyleReferences = ref(false)
const activeScriptStyle = computed(() => settings.script_style_templates.find((item) => item.id === activeScriptStyleId.value) ?? null)
const imageFolders = [
  { field: 'video_publish_cover_root', label: '视频发布封面目录' },
  { field: 'article_image_root', label: '文章图片目录' },
] as const
type ImageFolderSetting = typeof imageFolders[number]['field']
type FolderSetting = 'archive_root' | 'obsidian_reference_root' | ImageFolderSetting
const selectingFolder = ref<FolderSetting | null>(null)
const folderError = ref('')
const retentionDaysInput = ref<number | undefined>(settings.video_publish_retention_days)

// 「语音转写」页的云端转写列表与跳转状态
const modelProfiles = ref<ModelProfile[]>([])
const transcriptionProfiles = computed(() => modelProfiles.value.filter((item) => item.supports_audio_transcription))
const pendingModelProfileId = ref('')
const pendingOpenCreate = ref(false)

watch(() => settings.video_publish_retention_days, (value) => {
  retentionDaysInput.value = value
}, { immediate: true })

async function selectFolder(field: FolderSetting): Promise<void> {
  if (selectingFolder.value) return
  selectingFolder.value = field
  folderError.value = ''
  try {
    const result = await api.selectLocalFolder()
    if (result.path !== null) {
      settings[field] = result.path
      saveMessage.value = ''
      if (field === 'archive_root') clearSaveValidation()
    }
  } catch (error) {
    folderError.value = errorMessage(error)
  } finally {
    selectingFolder.value = null
  }
}

const selectingLibraryIndex = ref<number | null>(null)

async function selectLibraryFolder(index: number): Promise<void> {
  if (selectingLibraryIndex.value !== null || selectingFolder.value) return
  selectingLibraryIndex.value = index
  folderError.value = ''
  try {
    const result = await api.selectLocalFolder()
    if (result.path !== null && settings.obsidian_output_directories[index]) {
      settings.obsidian_output_directories[index].directory = result.path
      saveMessage.value = ''
    }
  } catch (error) {
    folderError.value = errorMessage(error)
  } finally {
    selectingLibraryIndex.value = null
  }
}

function addOutputDirectory(): void {
  settings.obsidian_output_directories.push({ name: '', directory: '' })
  saveMessage.value = ''
}

function removeOutputDirectory(index: number): void {
  settings.obsidian_output_directories.splice(index, 1)
  saveMessage.value = ''
}

function outputDirectoryError(): string {
  const entries = settings.obsidian_output_directories
  const unnamed = entries.find((item) => !item.name.trim())
  if (unnamed) return '请为每个知识库目录填写名称。'
  const unselected = entries.find((item) => !item.directory.trim())
  if (unselected) return '请为每个知识库目录选择输出文件夹。'
  const seen = new Set<string>()
  for (const item of entries) {
    const key = item.name.trim().toLowerCase()
    if (seen.has(key)) return '知识库名称不能重复，请换一个名称。'
    seen.add(key)
  }
  return ''
}

const selectedProvider = computed(() => modelProviders.value.find((item) => item.id === settings.model_provider) ?? null)

function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : '本机设置请求失败，请稍后重试。'
}

function cloneSettings(value: AppSettings): AppSettings {
  return JSON.parse(JSON.stringify(value)) as AppSettings
}

function applySettings(value: AppSettings): void {
  Object.assign(settings, value, {
    comment_analysis_options: value.comment_analysis_options ?? defaultCommentAnalysisOptions(),
    obsidian_output_directories: value.obsidian_output_directories ?? [],
  })
  if (!settings.script_style_templates.some((item) => item.id === activeScriptStyleId.value)) {
    activeScriptStyleId.value = settings.script_style_templates[0]?.id ?? ''
  }
}

function selectScriptStyle(value: string): void {
  activeScriptStyleId.value = value
  styleReferenceCheckMessage.value = ''
  checkedStyleReferencePaths.value = []
}

function addScriptStyleTemplate(): void {
  const template: ScriptStyleTemplate = {
    id: crypto.randomUUID(),
    name: '',
    instructions: '',
    enabled: true,
    reference_paths: [],
  }
  settings.script_style_templates.push(template)
  activeScriptStyleId.value = template.id
  saveMessage.value = ''
  styleReferenceCheckMessage.value = ''
}

function removeScriptStyleTemplate(): void {
  const current = activeScriptStyle.value
  if (!current || !window.confirm(`确定删除“${current.name || '未命名模板'}”吗？已创建任务中保存的模板快照不会受影响。`)) return
  settings.script_style_templates = settings.script_style_templates.filter((item) => item.id !== current.id)
  activeScriptStyleId.value = settings.script_style_templates[0]?.id ?? ''
  saveMessage.value = ''
  styleReferenceCheckMessage.value = ''
}

function addStyleReferencePath(): void {
  if (!activeScriptStyle.value) return
  activeScriptStyle.value.reference_paths.push('')
  styleReferenceCheckMessage.value = ''
  checkedStyleReferencePaths.value = []
}

function removeStyleReferencePath(index: number): void {
  activeScriptStyle.value?.reference_paths.splice(index, 1)
  styleReferenceCheckMessage.value = ''
  checkedStyleReferencePaths.value = []
}

async function checkStyleReferences(): Promise<void> {
  const template = activeScriptStyle.value
  const paths = template?.reference_paths.map((item) => item.trim()).filter(Boolean) ?? []
  if (!template || checkingStyleReferences.value) return
  if (!paths.length) {
    styleReferenceCheckMessage.value = '当前模板未关联参考 Markdown。'
    checkedStyleReferencePaths.value = []
    return
  }
  checkingStyleReferences.value = true
  styleReferenceCheckMessage.value = ''
  checkedStyleReferencePaths.value = []
  try {
    const result = await api.readReferenceNotes(paths)
    checkedStyleReferencePaths.value = result.items.map((item) => item.relative_path)
    styleReferenceCheckMessage.value = `已读取并校验 ${result.items.length} 篇参考 Markdown。`
  } catch (error) {
    styleReferenceCheckMessage.value = errorMessage(error)
  } finally {
    checkingStyleReferences.value = false
  }
}

function applyDefaultModelProfile(profile: ModelProfile | null): void {
  settings.model_provider = profile?.provider_id ?? null
  settings.model_id = profile?.model_id ?? null
  settings.asr_model_id = profile?.asr_model_id ?? null
  settings.model_base_url = profile?.model_base_url ?? null
}

function applyProviderOptions(value: unknown): boolean {
  if (!Array.isArray(value)) {
    modelProviders.value = []
    providerCatalogAvailable.value = false
    return false
  }
  modelProviders.value = value as ModelProviderOption[]
  providerCatalogAvailable.value = true
  return true
}

// zhw 2026-11-27 10:12:30 拆页后各设置页只负责自己的字段；保存时以基线补齐其余字段。
const pageFieldKeys: Record<SettingsTab, ReadonlyArray<keyof AppSettings>> = {
  folders: ['archive_root', 'obsidian_reference_root', 'obsidian_output_directories'],
  models: [],
  asr: ['local_asr_device'],
  agents: [],
  images: ['video_publish_cover_root', 'article_image_root'],
  cleanup: ['video_publish_auto_cleanup_enabled', 'video_publish_retention_days'],
  knowledge: ['knowledge_card_prompt'],
  'script-styles': ['script_style_templates'],
  comments: ['comment_analysis_options'],
  checks: [],
}

function currentPageSettings(): Partial<AppSettings> {
  const source = settings as unknown as Record<keyof AppSettings, unknown>
  const result: Record<string, unknown> = {}
  for (const key of pageFieldKeys[activeTab.value]) {
    result[key] = source[key]
  }
  if (activeTab.value === 'cleanup') {
    result.video_publish_retention_days = retentionDaysInput.value as number
  }
  return result as Partial<AppSettings>
}

function applySavedPageSettings(resultSettings: AppSettings): void {
  const target = settings as unknown as Record<keyof AppSettings, unknown>
  for (const key of pageFieldKeys[activeTab.value]) {
    target[key] = resultSettings[key]
  }
  // zhw 2026-11-27 10:40:12 保留期限输入是「发布文件清理」页的独立草稿，
  // 仅在保存该页时回写，避免其他页保存后覆盖清理页未保存的草稿。
  if (activeTab.value === 'cleanup') {
    retentionDaysInput.value = resultSettings.video_publish_retention_days
  }
  if (!settings.script_style_templates.some((item) => item.id === activeScriptStyleId.value)) {
    activeScriptStyleId.value = settings.script_style_templates[0]?.id ?? ''
  }
}

function requiredSettingsMessage(): string {
  saveFieldErrors.archive_root = ''

  if (activeTab.value === 'folders' && !settings.archive_root?.trim()) {
    saveFieldErrors.archive_root = '请选择媒体归档目录。'
    return saveFieldErrors.archive_root
  }
  if (activeTab.value === 'folders') {
    const libraryError = outputDirectoryError()
    if (libraryError) return libraryError
  }
  if (activeTab.value === 'script-styles') {
    const invalid = settings.script_style_templates.find((item) => !item.name.trim() || !item.instructions.trim())
    if (invalid) return '请为每个风格模板填写名称和写作要求后再保存。'
  }
  if (activeTab.value === 'comments') {
    const commentError = validateCommentAnalysisOptions(settings.comment_analysis_options)
    if (commentError) return commentError
  }
  if (activeTab.value === 'cleanup') {
    const retentionDays = retentionDaysInput.value
    if (typeof retentionDays !== 'number' || !Number.isInteger(retentionDays) || retentionDays < 1 || retentionDays > 3650) {
      return '视频发布文件保留期限请输入 1 到 3650 之间的整数天。'
    }
  }
  return ''
}

function clearSaveValidation(): void {
  saveFieldErrors.archive_root = ''
  saveReminder.value = ''
  formError.value = ''
}

function validateRequiredSettings(): boolean {
  saveReminder.value = requiredSettingsMessage()
  if (!saveReminder.value) return true

  formError.value = saveReminder.value
  if (saveFieldErrors.archive_root) document.querySelector<HTMLButtonElement>('[aria-label="选择媒体归档目录"]')?.focus()
  else if (activeTab.value === 'cleanup') document.querySelector<HTMLInputElement>('#video-publish-retention-days')?.focus()
  return false
}

async function loadDiagnostics(): Promise<void> {
  diagnosticsLoading.value = true
  diagnosticsError.value = ''
  try {
    diagnostics.value = await api.getDiagnostics()
  } catch (error) {
    diagnosticsError.value = errorMessage(error)
  } finally {
    diagnosticsLoading.value = false
  }
}

async function loadModelProfiles(): Promise<void> {
  try {
    modelProfiles.value = (await api.getModelProfiles()).items
  } catch {
    modelProfiles.value = []
  }
}

// zhw 2026-11-27 10:12:30 菜单切换不走路由跳转（KeepAlive 以 fullPath 作为组件 key，
// 导航会整页重挂载并丢失草稿），改用 replaceState 静默同步地址栏；刷新与返回仍可定位。
function syncTabToUrl(tab: SettingsTab): void {
  const fullPath = router.resolve({ name: 'settings', query: { tab } }).fullPath
  const state = { ...(window.history.state ?? {}), current: fullPath, replaced: true, scroll: null }
  window.history.replaceState(state, '', fullPath)
}

function switchSettingsTab(tab: SettingsTab): void {
  if (!settingsTabs.includes(tab) || tab === activeTab.value) return
  activeTab.value = tab
  syncTabToUrl(tab)
}

// 「语音转写」页跳到「云端模型」页并打开指定档案；面板按 props 在挂载时应用。
async function openModelProfile(profileId: string): Promise<void> {
  pendingModelProfileId.value = profileId
  pendingOpenCreate.value = false
  activeTab.value = 'models'
  syncTabToUrl('models')
  await nextTick()
  pendingModelProfileId.value = ''
}

async function openCreateModelProfile(): Promise<void> {
  pendingOpenCreate.value = true
  pendingModelProfileId.value = ''
  activeTab.value = 'models'
  syncTabToUrl('models')
  await nextTick()
  pendingOpenCreate.value = false
}

function formatCheckedAt(value: string | null): string {
  if (!value) return '暂无实测时间'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '实测时间未知' : date.toLocaleString('zh-CN')
}

async function loadSettings(): Promise<void> {
  loading.value = true
  settingsLoadError.value = ''
  formError.value = ''
  try {
    const config = await api.getConfig()
    const hasProviderCatalog = applyProviderOptions(config.model_providers)
    defaultKnowledgeCardPrompt.value = config.default_knowledge_card_prompt
    applySettings(config.settings)
    savedSettings.value = cloneSettings(config.settings)
    await nextTick()
    directoryConflicts.value = config.directory_conflicts
    if (!hasProviderCatalog) {
      formError.value = '本机服务版本较旧，尚未提供模型服务商列表。请完全退出并重新启动工作台后重试。'
    }
  } catch (error) {
    settingsLoadError.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}

const saveSuccessMessages: Record<SettingsTab, string> = {
  folders: '设置已保存。',
  models: '设置已保存。',
  asr: '计算设备设置已保存。',
  agents: '设置已保存。',
  images: '图片保存目录已保存。',
  cleanup: '清理设置已保存。',
  knowledge: '知识卡总结提示词已保存。',
  'script-styles': '口播稿风格模板已保存。',
  comments: '评论分析设置已保存。',
  checks: '设置已保存。',
}

async function saveSettings(): Promise<void> {
  if (saving.value || !validateRequiredSettings()) return
  saving.value = true
  formError.value = ''
  saveReminder.value = ''
  saveMessage.value = ''
  try {
    // zhw 2026-11-27 10:12:30 只提交当前页字段：以已保存配置为基线合并，其他页草稿不随本次保存提交。
    const payload: AppSettings = { ...savedSettings.value, ...currentPageSettings() }
    const result = await api.saveConfig(payload)
    savedSettings.value = cloneSettings(result.settings)
    applySavedPageSettings(result.settings)
    const hasProviderCatalog = applyProviderOptions(result.model_providers)
    defaultKnowledgeCardPrompt.value = result.default_knowledge_card_prompt
    directoryConflicts.value = result.directory_conflicts
    if (!hasProviderCatalog) {
      formError.value = '设置已保存，但本机服务版本较旧，尚未提供模型服务商列表。请完全退出并重新启动工作台。'
    }
    const cleanedCount = result.video_publish_media_cleanup?.cleaned_batches || 0
    saveMessage.value = cleanedCount
      ? `${saveSuccessMessages[activeTab.value]}并清理了 ${cleanedCount} 条到期任务的本机视频文件。`
      : saveSuccessMessages[activeTab.value]
    await loadDiagnostics()
  } catch (error) {
    formError.value = errorMessage(error)
    saveReminder.value = formError.value
  } finally {
    saving.value = false
  }
}

async function readReferences(): Promise<void> {
  const paths = referencePaths.value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean)
  if (!paths.length || readingReferences.value) return
  readingReferences.value = true
  referenceMessage.value = ''
  referenceNotes.value = []
  try {
    const result = await api.readReferenceNotes(paths)
    referenceNotes.value = result.items
    referenceMessage.value = result.scope
  } catch (error) {
    referenceMessage.value = errorMessage(error)
  } finally {
    readingReferences.value = false
  }
}

watch(() => route.query.tab, (value) => {
  const tab = normalizeTab(value)
  if (tab && tab !== activeTab.value) activeTab.value = tab
})
watch(activeTab, (tab) => {
  clearSaveValidation()
  // 「语音转写」页展示云端转写档案，切回时重新读取以反映「云端模型」页的最新修改。
  if (tab === 'asr') void loadModelProfiles()
})

onMounted(() => {
  void loadSettings()
  void loadDiagnostics()
  void loadModelProfiles()
  void overview.loadOverview()
})
</script>

<template>
  <el-config-provider :locale="zhCn">
    <div class="settings-view">
      <div class="settings-layout">
        <nav class="settings-nav" aria-label="设置分组菜单">
          <el-menu
            :key="activeTab"
            :default-active="activeTab"
            class="settings-menu"
            @select="(index: string) => switchSettingsTab(index as SettingsTab)"
          >
          <el-menu-item-group v-for="group in settingsGroups" :key="group.id" class="settings-menu-group">
            <template #title><span class="settings-menu-group-title">{{ group.title }}</span></template>
            <el-menu-item v-for="item in group.items" :key="item.id" :index="item.id" class="settings-menu-item">
              <ElIcon><component :is="item.icon" /></ElIcon>
              <span>{{ item.label }}</span>
            </el-menu-item>
          </el-menu-item-group>
          </el-menu>
        </nav>

        <div class="settings-page">
          <header class="settings-page-head">
            <h1>{{ activeTabLabel }}</h1>
            <div class="settings-page-picker">
              <label class="form-label" for="settings-page-select">切换设置项</label>
              <el-select
                id="settings-page-select"
                :model-value="activeTab"
                popper-class="settings-theme-popper"
                aria-label="切换设置项"
                @update:model-value="(value: unknown) => switchSettingsTab(value as SettingsTab)"
              >
                <el-option-group v-for="group in settingsGroups" :key="group.id" :label="group.title">
                  <el-option v-for="item in group.items" :key="item.id" :label="item.label" :value="item.id" />
                </el-option-group>
              </el-select>
            </div>
          </header>

          <p v-if="loading" class="panel panel-pad" role="status">正在读取本机设置…</p>
          <section v-else-if="settingsLoadError" class="panel panel-pad" role="alert" aria-label="无法读取本机设置">
            <p>无法读取本机设置：{{ settingsLoadError }}</p>
            <el-button type="primary" @click="loadSettings">重试读取</el-button>
          </section>
          <template v-else>
            <el-alert
              v-if="!providerCatalogAvailable"
              class="settings-version-alert"
              type="warning"
              :closable="false"
              show-icon
              role="alert"
            >当前前端与本机服务版本不一致。页面已避免崩溃，但模型服务商选择不可用；请完全退出并重新启动工作台。</el-alert>

          <!-- 目录与知识库 -->
          <div v-if="activeTab === 'folders'" class="settings-grid settings-single-column"><div class="stack">
            <section class="panel settings-section" aria-labelledby="archive-root-title">
              <div class="panel-head">
                <div><h2 id="archive-root-title">本机目录</h2><p>从本机选择文件夹，保存时会检查访问权限，路径只用于本机处理。</p></div>
              </div>

              <span id="archive-root-label" class="form-label settings-field"><span class="required-marker" aria-hidden="true">*</span>媒体归档目录</span>
              <div class="folder-setting">
                <output id="archive-root" class="folder-path" :class="{ 'is-invalid': Boolean(saveFieldErrors.archive_root) }" :aria-invalid="Boolean(saveFieldErrors.archive_root)" aria-labelledby="archive-root-label" aria-live="polite">{{ settings.archive_root || '尚未选择文件夹' }}</output>
                <el-button size="small" aria-label="选择媒体归档目录" :disabled="!!selectingFolder || saving" @click="selectFolder('archive_root')">{{ selectingFolder === 'archive_root' ? '选择中…' : '选择文件夹' }}</el-button>
                <el-button v-if="settings.archive_root" size="small" link type="primary" aria-label="清除媒体归档目录" :disabled="!!selectingFolder || saving" @click="settings.archive_root = null; saveMessage = ''; clearSaveValidation()">清除</el-button>
              </div>
              <p v-if="saveFieldErrors.archive_root" class="required-field-error" role="alert">{{ saveFieldErrors.archive_root }}</p>
              <p class="helper">下载与导入媒体会复制到此目录。选择后请保存设置。</p>

              <div class="settings-divider"></div>
              <span id="obsidian-reference-root-label" class="form-label settings-field">知识库风格参考目录</span>
              <div class="folder-setting">
                <output id="obsidian-reference-root" class="folder-path" aria-labelledby="obsidian-reference-root-label" aria-live="polite">{{ settings.obsidian_reference_root || '尚未选择文件夹' }}</output>
                <el-button size="small" aria-label="选择知识库风格参考目录" :disabled="!!selectingFolder || saving" @click="selectFolder('obsidian_reference_root')">{{ selectingFolder === 'obsidian_reference_root' ? '选择中…' : '选择文件夹' }}</el-button>
                <el-button v-if="settings.obsidian_reference_root" size="small" link type="primary" aria-label="清除知识库风格参考目录" :disabled="!!selectingFolder || saving" @click="settings.obsidian_reference_root = null; saveMessage = ''">清除</el-button>
              </div>
              <p class="helper">工作台只会读取你明确选择的参考范围；该目录必须已存在。</p>

              <div class="settings-divider"></div>
              <div class="library-list-head">
                <span id="obsidian-output-libraries-label" class="form-label settings-field">知识库输出目录</span>
                <el-button size="small" aria-label="添加知识库输出目录" :disabled="saving || !!selectingFolder || selectingLibraryIndex !== null" @click="addOutputDirectory">＋ 添加知识库目录</el-button>
              </div>
              <p class="helper">审核通过的知识卡会写入这些目录；配置多个时，审核通过前会让你选择写入哪个知识库。</p>
              <div v-if="settings.obsidian_output_directories.length" class="output-library-list" role="list">
                <div
                  v-for="(entry, index) in settings.obsidian_output_directories"
                  :key="index"
                  class="output-library-row"
                  role="listitem"
                  :aria-label="`知识库目录 ${index + 1}`"
                >
                  <el-input
                    v-model="entry.name"
                    class="output-library-name"
                    maxlength="64"
                    :disabled="saving"
                    :aria-label="`知识库 ${index + 1} 名称`"
                    placeholder="知识库名称，例如：职场干货"
                  />
                  <output class="folder-path output-library-path" :aria-label="`知识库 ${index + 1} 输出目录`" aria-live="polite">{{ entry.directory || '尚未选择文件夹' }}</output>
                  <el-button
                    size="small"
                    :aria-label="`选择知识库 ${index + 1} 输出目录`"
                    :disabled="saving || !!selectingFolder || selectingLibraryIndex !== null"
                    @click="selectLibraryFolder(index)"
                  >{{ selectingLibraryIndex === index ? '选择中…' : '选择文件夹' }}</el-button>
                  <el-button
                    v-if="entry.directory"
                    size="small"
                    link
                    type="primary"
                    :aria-label="`清除知识库 ${index + 1} 输出目录`"
                    :disabled="saving || !!selectingFolder || selectingLibraryIndex !== null"
                    @click="entry.directory = ''; saveMessage = ''"
                  >清除</el-button>
                  <el-button
                    size="small"
                    link
                    type="danger"
                    :aria-label="`移除知识库目录 ${index + 1}`"
                    :disabled="saving || !!selectingFolder || selectingLibraryIndex !== null"
                    @click="removeOutputDirectory(index)"
                  >移除</el-button>
                </div>
              </div>
              <p v-else class="helper">尚未配置知识库输出目录；审核通过的知识卡将只完成审核，不写入文件。</p>
              <p class="helper">写入前仍会逐个检查目录权限与文件冲突。</p>
              <el-alert v-if="folderError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ folderError }}</el-alert>

              <el-collapse class="settings-advanced">
                <el-collapse-item title="按需读取参考文档" name="reference-paths">
                  <label class="form-label settings-field" for="obsidian-reference-paths">本次要读取的参考 Markdown 相对路径</label>
                  <el-input
                    id="obsidian-reference-paths"
                    v-model="referencePaths"
                    class="reference-paths-input"
                    type="textarea"
                    :rows="3"
                    maxlength="5000"
                    placeholder="每行一个，例如：写作风格/口播范例.md"
                  />
                  <p class="helper">读取范围仅限这里逐项指定的 `.md` 文件；不会遍历整个 Vault。</p>
                  <el-button size="small" :disabled="readingReferences || !referencePaths.trim()" @click="readReferences">
                    {{ readingReferences ? '正在读取…' : '读取选定参考文档' }}
                  </el-button>
                  <p v-if="referenceMessage" class="helper" role="status">{{ referenceMessage }}</p>
                  <el-collapse class="reference-notes">
                    <el-collapse-item v-for="note in referenceNotes" :key="note.relative_path" :name="note.relative_path">
                      <template #title>{{ note.title }} · {{ note.relative_path }}</template>
                      <pre class="reference-note-pre">{{ note.content }}</pre>
                    </el-collapse-item>
                  </el-collapse>
                </el-collapse-item>
              </el-collapse>

              <el-alert v-if="directoryConflicts.length" class="settings-form-alert" type="warning" :closable="false" show-icon role="status">
                {{ directoryConflicts.map((item) => item.message).join(' ') }}
              </el-alert>
              <div class="settings-form-actions">
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                </div>
                <div class="form-submit-actions">
                  <el-button type="primary" :disabled="saving || !!selectingFolder" @click="saveSettings">
                    {{ saving ? '正在保存…' : '检查并保存设置' }}
                  </el-button>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </div>
            </section>
          </div></div>

          <!-- 云端模型 -->
          <div v-else-if="activeTab === 'models'" class="settings-grid settings-single-column"><div class="stack">
            <ModelProfilesPanel
              :providers="modelProviders"
              :initial-profile-id="pendingModelProfileId"
              :open-create="pendingOpenCreate"
              @default-profile-updated="applyDefaultModelProfile"
            />
          </div></div>

          <!-- 语音转写 -->
          <div v-else-if="activeTab === 'asr'" class="settings-grid settings-single-column"><div class="stack">
            <section class="panel settings-section" aria-labelledby="local-asr-title">
              <div class="panel-head"><div><h2 id="local-asr-title">本机转写状态</h2><p>检查本机转写组件与模型下载状态；音频不上传。</p></div></div>
              <LocalAsrSettings v-model:device="settings.local_asr_device" />
              <p class="helper settings-field">修改「高级设置」中的计算设备后，点击保存；设备设置保存后作用于新建任务。</p>
              <div class="settings-form-actions">
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                </div>
                <div class="form-submit-actions">
                  <el-button type="primary" :disabled="saving" @click="saveSettings">{{ saving ? '正在保存…' : '保存计算设备设置' }}</el-button>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </div>
            </section>

            <section class="panel settings-section" aria-labelledby="cloud-asr-title">
              <div class="panel-head"><div><h2 id="cloud-asr-title">云端转写</h2><p>使用「云端模型」中支持语音转写的配置；云端转写模型 ID 随对应模型档案保存。</p></div></div>
              <ul v-if="transcriptionProfiles.length" class="cloud-asr-list" aria-label="支持转写的云端模型配置">
                <li v-for="profile in transcriptionProfiles" :key="profile.id" class="cloud-asr-item">
                  <div class="cloud-asr-copy">
                    <strong>{{ profile.name }}</strong>
                    <span>{{ profile.provider_name }} · ASR 模型 {{ profile.asr_model_id || '未配置' }}</span>
                  </div>
                  <el-tag :type="profile.credential.configured ? 'success' : 'warning'" effect="plain">{{ profile.credential.configured ? 'API Key 已配置' : 'API Key 未配置' }}</el-tag>
                  <el-button size="small" :aria-label="`编辑配置 ${profile.name}`" @click="openModelProfile(profile.id)">编辑配置</el-button>
                </li>
              </ul>
              <p v-else class="helper">还没有支持语音转写的云端模型配置。</p>
              <div class="cloud-asr-actions">
                <el-button size="small" type="primary" plain @click="openCreateModelProfile">添加云端模型</el-button>
                <p class="helper">新建任务和任务重试时，仍在各自任务中选择转写方式与模型。</p>
              </div>
            </section>
          </div></div>

          <!-- 本机 AI 智能体 -->
          <div v-else-if="activeTab === 'agents'" class="settings-grid settings-single-column"><div class="stack">
            <LocalDoubaoAccountPanel />
          </div></div>

          <!-- 图片保存目录 -->
          <div v-else-if="activeTab === 'images'" class="settings-grid settings-single-column"><div class="stack">
            <section class="panel settings-section" aria-labelledby="image-storage-title">
              <div class="panel-head">
                <div><h2 id="image-storage-title">图片保存目录</h2><p>更换目录后，新图片保存到所选位置，已有图片仍从原位置读取。</p></div>
              </div>
              <template v-for="folder in imageFolders" :key="folder.field">
                <span :id="`${folder.field}-label`" class="form-label settings-field">{{ folder.label }}</span>
                <div class="folder-setting">
                  <output class="folder-path" :aria-labelledby="`${folder.field}-label`" aria-live="polite">{{ settings[folder.field] || '保存后使用系统默认目录' }}</output>
                  <el-button size="small" :aria-label="`选择${folder.label}`" :disabled="!!selectingFolder || saving" @click="selectFolder(folder.field)">{{ selectingFolder === folder.field ? '选择中…' : '选择文件夹' }}</el-button>
                  <el-button v-if="settings[folder.field]" size="small" link type="primary" :aria-label="`恢复${folder.label}默认值`" :disabled="!!selectingFolder || saving" @click="settings[folder.field] = null; saveMessage = ''; folderError = ''">恢复默认</el-button>
                </div>
              </template>
              <el-alert v-if="folderError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ folderError }}</el-alert>
              <div class="settings-form-actions">
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                </div>
                <div class="form-submit-actions">
                  <el-button type="primary" :disabled="saving || !!selectingFolder" @click="saveSettings">{{ saving ? '正在保存…' : '保存图片目录' }}</el-button>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </div>
            </section>
          </div></div>

          <!-- 发布文件清理 -->
          <div v-else-if="activeTab === 'cleanup'" class="settings-grid settings-single-column"><div class="stack">
            <section class="panel settings-section" aria-labelledby="video-publish-cleanup-title">
              <div class="panel-head"><div><h2 id="video-publish-cleanup-title">视频发布文件清理</h2><p>任务记录和原创视频保留；封面按保存时配置的目录清理，旧任务的视频副本也会按规则清理。</p></div></div>
              <el-checkbox v-model="settings.video_publish_auto_cleanup_enabled" :disabled="saving" class="settings-field settings-check">自动清理已到期的视频发布文件</el-checkbox>
              <label class="form-label settings-field" for="video-publish-retention-days">保留期限</label>
              <div class="folder-setting">
                <el-input-number
                  id="video-publish-retention-days"
                  v-model="retentionDaysInput"
                  :min="1"
                  :max="3650"
                  :step="1"
                  controls-position="right"
                  :disabled="saving"
                  aria-describedby="video-publish-cleanup-help"
                />
                <span>天</span>
              </div>
              <p id="video-publish-cleanup-help" class="helper">默认开启，15 天。所有平台结果明确结束后开始计时；排队中、发布中、待确认和结果未知的任务不会清理。到期后清理任务封面和旧任务的视频副本，保留原创视频及历史记录；失败任务清理后需重新选择视频和封面创建任务。已有任务也按其完成时间计算。</p>
              <div class="settings-form-actions">
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                </div>
                <div class="form-submit-actions">
                  <el-button type="primary" :disabled="saving" @click="saveSettings">{{ saving ? '正在保存…' : '保存清理设置' }}</el-button>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </div>
            </section>
          </div></div>

          <!-- 知识卡提示词 -->
          <div v-else-if="activeTab === 'knowledge'" class="settings-grid settings-single-column"><div class="stack">
            <section class="panel settings-section" aria-labelledby="knowledge-card-prompt-title">
              <div class="panel-head">
                <div><h2 id="knowledge-card-prompt-title">知识卡总结提示词</h2><p>生成知识卡时自动使用，可按你的阅读习惯修改；此设置只影响知识卡。</p></div>
                <el-button link type="primary" :disabled="saving || !defaultKnowledgeCardPrompt" @click="settings.knowledge_card_prompt = defaultKnowledgeCardPrompt; saveMessage = ''">恢复默认</el-button>
              </div>
              <label class="form-label" for="knowledge-card-prompt">总结要求</label>
              <el-input
                id="knowledge-card-prompt"
                v-model="settings.knowledge_card_prompt"
                type="textarea"
                :rows="7"
                maxlength="20000"
                :disabled="saving"
                aria-describedby="knowledge-card-prompt-help"
              />
              <p id="knowledge-card-prompt-help" class="helper">系统会固定知识卡的输出字段，并要求只根据整篇口播稿总结；知识点数量按文案语义决定。{{ settings.knowledge_card_prompt.length.toLocaleString('zh-CN') }} / 20,000 字符</p>
              <div class="settings-form-actions">
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                </div>
                <div class="form-submit-actions">
                  <el-button type="primary" :disabled="saving" @click="saveSettings">{{ saving ? '正在保存…' : '保存提示词' }}</el-button>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </div>
            </section>
          </div></div>

          <!-- 口播稿风格 -->
          <section v-else-if="activeTab === 'script-styles'" class="panel settings-section script-style-manager" aria-labelledby="script-style-manager-title">
            <div class="panel-head">
              <div><h2 id="script-style-manager-title">口播稿风格模板</h2><p>模板定义生成表达方式；新稿事实以原视频最终识别文案为准。创建素材时从已启用模板中手动多选。</p></div>
            </div>
            <el-alert class="script-style-info" type="info" :closable="false" show-icon role="note">每个模板可以关联多篇 Markdown 范例。系统只读取模板明确列出的文件；范例只影响写法，不会作为事实来源。参考路径使用「目录与知识库」中设置的知识库风格参考目录。</el-alert>

            <div class="script-style-layout">
              <aside class="script-style-sidebar" aria-label="口播稿风格模板列表">
                <div class="script-style-sidebar-head"><strong>我的风格模板</strong><el-tag type="info" effect="plain">{{ settings.script_style_templates.length }}</el-tag></div>
                <el-menu :default-active="activeScriptStyleId" class="script-style-menu" @select="selectScriptStyle">
                  <el-menu-item v-for="template in settings.script_style_templates" :key="template.id" :index="template.id">
                    <span class="script-style-menu-name">{{ template.name || '未命名模板' }}</span>
                    <el-tag size="small" :type="template.enabled ? 'success' : 'info'" effect="plain">{{ template.enabled ? '启用' : '停用' }}</el-tag>
                  </el-menu-item>
                </el-menu>
                <el-button class="script-style-add" @click="addScriptStyleTemplate">＋ 新建风格模板</el-button>
                <p class="helper">停用的模板不会出现在新建素材的选择列表中。已创建任务会保留当时的模板快照。</p>
              </aside>

              <section v-if="activeScriptStyle" class="script-style-detail" aria-label="编辑风格模板">
                <div class="script-style-detail-head">
                  <div><h3>{{ activeScriptStyle.name || '新建风格模板' }}</h3><p>设置名称、写作要求和风格参考 Markdown。</p></div>
                  <el-switch v-model="activeScriptStyle.enabled" inline-prompt active-text="启用" inactive-text="停用" :disabled="saving" aria-label="启用风格模板" />
                </div>

                <div class="script-style-field">
                  <label class="form-label" for="script-style-name">模板名称 <span class="required-marker" aria-hidden="true">*</span></label>
                  <el-input id="script-style-name" v-model="activeScriptStyle.name" maxlength="64" show-word-limit :disabled="saving" placeholder="例如：真实故事叙述" />
                </div>
                <div class="script-style-field">
                  <label class="form-label" for="script-style-instructions">写作要求 <span class="required-marker" aria-hidden="true">*</span></label>
                  <el-input
                    id="script-style-instructions"
                    v-model="activeScriptStyle.instructions"
                    type="textarea"
                    :rows="8"
                    maxlength="8000"
                    show-word-limit
                    :disabled="saving"
                    placeholder="描述叙述口吻、节奏、结构、句式等要求；不要在这里写需要模型补充的事实。"
                  />
                </div>

                <div class="script-style-field">
                  <div class="script-style-reference-head">
                    <div><span class="form-label">风格参考 Markdown</span><p class="helper">填写相对路径，例如：写作风格/科普讲解样例.md</p></div>
                    <el-button size="small" :disabled="saving" @click="addStyleReferencePath">＋ 添加参考文档</el-button>
                  </div>
                  <div v-if="activeScriptStyle.reference_paths.length" class="script-style-reference-list">
                    <div v-for="(path, index) in activeScriptStyle.reference_paths" :key="`${activeScriptStyle.id}-${index}`" class="script-style-reference-row">
                      <el-input v-model="activeScriptStyle.reference_paths[index]" maxlength="1024" :disabled="saving" placeholder="相对于知识库风格参考目录的 .md 路径" />
                      <el-tag v-if="checkedStyleReferencePaths.includes(path.trim())" type="success" effect="plain">路径有效</el-tag>
                      <el-button link type="danger" :disabled="saving" :aria-label="`移除参考文档 ${path || index + 1}`" @click="removeStyleReferencePath(index)">移除</el-button>
                    </div>
                  </div>
                  <el-empty v-else class="script-style-reference-empty" description="尚未添加参考文档" :image-size="52" />
                  <div class="script-style-reference-actions">
                    <el-button size="small" :disabled="saving || checkingStyleReferences" @click="checkStyleReferences">{{ checkingStyleReferences ? '正在检查…' : '检查参考文件' }}</el-button>
                    <span v-if="styleReferenceCheckMessage" class="helper" role="status">{{ styleReferenceCheckMessage }}</span>
                  </div>
                </div>

                <div class="script-style-detail-actions">
                  <el-button type="danger" plain :disabled="saving" @click="removeScriptStyleTemplate">删除模板</el-button>
                  <el-button type="primary" :disabled="saving || !!selectingFolder" @click="saveSettings">{{ saving ? '正在保存…' : '保存风格模板' }}</el-button>
                </div>
                <div aria-live="polite">
                  <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
                  <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
                  <p v-if="saveReminder" class="task-submit-reminder" role="alert">{{ saveReminder }}</p>
                </div>
              </section>
              <el-empty v-else class="script-style-no-selection" description="暂无风格模板，请先新建一个模板。">
                <el-button type="primary" @click="addScriptStyleTemplate">新建风格模板</el-button>
              </el-empty>
            </div>
          </section>

          <!-- 评论分析 -->
          <div v-else-if="activeTab === 'comments'" class="settings-grid settings-single-column"><section class="panel settings-section">
            <div class="panel-head"><div><h2>评论分析设置</h2><p>作为新建分析的默认设置；已开始的分析保留原有配置。开始分析前仍需确认范围和费用。</p></div></div>
            <CommentAnalysisOptionsForm v-model="settings.comment_analysis_options" />
            <p v-if="validateCommentAnalysisOptions(settings.comment_analysis_options)" class="required-field-error" role="alert">{{ validateCommentAnalysisOptions(settings.comment_analysis_options) }}</p>
            <div class="settings-form-actions">
              <el-alert v-if="formError" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ formError }}</el-alert>
              <el-alert v-if="saveMessage" class="settings-form-alert" type="success" :closable="false" show-icon role="status">{{ saveMessage }}</el-alert>
              <el-button type="primary" :disabled="saving || !!validateCommentAnalysisOptions(settings.comment_analysis_options)" @click="saveSettings">{{ saving ? '正在保存…' : '保存评论分析设置' }}</el-button>
            </div>
          </section></div>

          <!-- 运行检查 -->
          <div v-else-if="activeTab === 'checks'" class="settings-grid settings-checks-grid">
            <section class="panel settings-section" aria-labelledby="diagnostics-title">
              <div class="panel-head"><div><h2 id="diagnostics-title">本机运行自检</h2><p>检查本地依赖、数据库、目录和工作台前端。</p></div><el-button link type="primary" :disabled="diagnosticsLoading" @click="loadDiagnostics">{{ diagnosticsLoading ? '检查中…' : '重新检查' }}</el-button></div>
              <DiagnosticsPanel :results="diagnostics" :loading="diagnosticsLoading" :error="diagnosticsError" />
            </section>
            <section class="panel settings-section" aria-labelledby="platform-status-title">
              <div class="panel-head"><div><h2 id="platform-status-title">平台实测记录</h2><p>历史测试结果不代表当前账号登录状态或长期可用性。</p></div><el-button link type="primary" :disabled="overview.state.loading" @click="overview.loadOverview">{{ overview.state.loading ? '读取中…' : '重新读取' }}</el-button></div>
              <el-alert v-if="overview.state.error" class="settings-form-alert" type="error" :closable="false" show-icon role="alert">{{ overview.state.error }}</el-alert>
              <p v-else-if="overview.state.loading" class="helper" role="status">正在读取平台实测记录…</p>
              <ul v-else-if="overview.state.platforms.length" class="platform-status-list" aria-label="平台实测记录">
                <li v-for="platform in overview.state.platforms" :key="platform.id">
                  <div class="platform-status-head">
                    <span class="platform-status-brand">
                      <PlatformLogo class="platform-status-logo" :platform-id="platform.id" :name="platform.name" />
                      <strong>{{ platform.name }}</strong>
                    </span>
                    <el-tag :type="platform.validation_status === '未验证' ? 'warning' : 'success'">{{ platform.validation_status }}</el-tag>
                  </div>
                  <p>{{ platform.summary || '暂无补充说明' }}</p>
                  <small>{{ formatCheckedAt(platform.checked_at) }}</small>
                </li>
              </ul>
              <p v-else class="helper">暂无平台实测记录。</p>
            </section>
          </div>
          </template>
        </div>
      </div>
    </div>
  </el-config-provider>
</template>

<style scoped>
/* —— 排版系统 v2 试点:共享类在本页(含子面板)的覆盖(全量落地时上移 styles.css)—— */
.settings-view :deep(.panel-head p) { margin: 4px 0 0; color: var(--text-tertiary); font-size: var(--fs-body-sm); }
.settings-view :deep(.helper) { color: var(--text-tertiary); font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.settings-view :deep(.form-label) { color: var(--text-primary); font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); }

/* —— Element Plus 主题:令牌对接(弹层在 body 下,另见末尾全局 popper 块)—— */
.settings-view {
  --el-color-primary: var(--pine);
  --el-color-primary-light-3: var(--pine-2);
  --el-color-primary-light-9: var(--pine-soft);
  --el-color-danger: var(--danger);
  --el-color-danger-light-9: var(--danger-soft);
  --el-color-warning: var(--warning);
  --el-color-warning-light-9: var(--warning-soft);
  --el-color-success: var(--success);
  --el-color-success-light-9: var(--success-soft);
  --el-color-info: var(--pine);
  --el-color-info-light-9: var(--pine-soft);
  --el-text-color-primary: var(--text-primary);
  --el-text-color-regular: var(--text-secondary);
  --el-text-color-placeholder: var(--text-placeholder);
  --el-border-color: var(--line);
  --el-bg-color: var(--paper);
  --el-fill-color-blank: var(--paper);
  --el-font-size-base: var(--fs-body);
  --el-border-radius-base: 6px;
}

/* —— 按钮:对齐本页原 .button / .button-small 高度与字号 —— */
.settings-view :deep(.el-button) { height: 36px; margin-left: 0; font-size: var(--fs-body-sm); font-weight: var(--fw-medium); }
.settings-view :deep(.el-button--small) { height: 32px; padding: 0 11px; }
.settings-view :deep(.el-button.is-link) { height: auto; padding: 0; }

/* —— 分组侧栏布局（设计稿 32 方案 A）—— */
.settings-layout { display: grid; grid-template-columns: minmax(180px, 224px) minmax(0, 1fr); gap: 20px; align-items: start; }
.settings-nav {
  min-width: 0;
  position: sticky;
  top: calc(48px + 35px + 16px);
  align-self: start;
  max-height: calc(100dvh - 48px - 35px - 32px);
  overflow-y: auto;
  overscroll-behavior: contain;
}
.settings-view :deep(.settings-menu) { border-right: 0; background: transparent; }
.settings-view :deep(.settings-menu-group) { padding-bottom: 10px; }
.settings-view :deep(.settings-menu-group + .settings-menu-group) { padding-top: 8px; border-top: 1px solid var(--line); }
.settings-view :deep(.settings-menu-group .el-menu-item-group__title) { padding: 8px 10px 5px; color: var(--text-primary); font-size: var(--fs-title-lg); font-weight: var(--fw-semibold); line-height: var(--lh-tight); }
.settings-menu-group-title { display: block; }
.settings-view :deep(.settings-menu-item) { height: 40px; margin: 1px 0; padding: 0 12px !important; border-radius: 11px; color: var(--text-secondary); font-size: var(--fs-body); font-weight: var(--fw-regular); line-height: var(--lh-tight); }
.settings-view :deep(.settings-menu-item .el-icon) { display: inline-flex; flex: 0 0 18px; width: 18px; height: 18px; margin-right: 10px; color: var(--text-tertiary); font-size: 18px; }
.settings-view :deep(.settings-menu-item .el-icon svg) { display: block; width: 100%; height: 100%; }
.settings-view :deep(.settings-menu-item:not(.is-active):hover) { background: var(--blue-soft); color: var(--blue); }
.settings-view :deep(.settings-menu-item:not(.is-active):hover .el-icon) { color: var(--blue); }
.settings-view :deep(.settings-menu-item.is-active) { background: var(--pine-soft); color: var(--pine); font-weight: var(--fw-semibold); }
.settings-view :deep(.settings-menu-item.is-active .el-icon) { color: var(--pine); }
.settings-view :deep(.settings-menu-item:focus-visible) { outline: 2px solid var(--pine); outline-offset: 1px; }
.settings-page { min-width: 0; }
.settings-page-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 0 0 14px; min-width: 0; }
.settings-page-head h1 { margin: 0; color: var(--text-primary); font-size: var(--fs-title-xl); font-weight: var(--fw-semibold); line-height: var(--lh-tight); }
.settings-page-picker { display: none; align-items: center; gap: 8px; min-width: 0; }
.settings-page-picker .form-label { margin: 0; white-space: nowrap; }
.settings-page-picker .el-select { width: min(220px, 56vw); }

/* —— 窄屏：菜单收为页头「切换设置项」入口，正文占满可用宽度 —— */
@media (max-width: 900px) {
  .settings-layout { grid-template-columns: minmax(0, 1fr); }
  .settings-nav { display: none; }
  .settings-page-picker { display: flex; }
}

/* —— 语音转写页：云端转写配置列表 —— */
.cloud-asr-list { display: grid; gap: 8px; margin: 0; padding: 0; list-style: none; }
.cloud-asr-item { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; padding: 10px 12px; border: 1px solid var(--line); border-radius: 8px; background: var(--paper-2); }
.cloud-asr-copy { display: grid; gap: 3px; min-width: 0; flex: 1 1 240px; }
.cloud-asr-copy strong { color: var(--text-primary); font-size: var(--fs-body); font-weight: var(--fw-semibold); overflow-wrap: anywhere; }
.cloud-asr-copy span { color: var(--text-tertiary); font-size: var(--fs-body-sm); overflow-wrap: anywhere; }
.cloud-asr-actions { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 12px; }
.settings-version-alert { margin-bottom: 14px; }
.settings-form-alert { margin: 0 0 6px; }
.settings-form-alert:last-child { margin-bottom: 0; }

/* —— 折叠面板 el-collapse 对齐原 details/summary —— */
.settings-view :deep(.el-collapse) { --el-collapse-header-height: 34px; border-top: 0; border-bottom: 0; }
.settings-view :deep(.el-collapse-item__header) { border-bottom: 0; background: transparent; color: var(--pine); font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); }
.settings-view :deep(.el-collapse-item__wrap) { border-bottom: 0; background: transparent; }
.settings-view :deep(.el-collapse-item__content) { padding-bottom: 4px; color: var(--text-secondary); }
.settings-advanced { margin-top: 16px; }

/* —— 知识库输出目录：多行（名称 + 目录）配置 —— */
.library-list-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; }
.output-library-list { display: grid; gap: 10px; }
.output-library-row {
  display: grid;
  grid-template-columns: minmax(160px, 220px) minmax(0, 1fr) auto auto auto;
  align-items: center;
  gap: 8px;
  min-width: 0;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--surface);
}
.output-library-row .output-library-path { align-self: stretch; display: flex; align-items: center; }
.settings-view :deep(.output-library-name .el-input__inner) { font-size: var(--fs-body-sm); }
@media (max-width: 900px) {
  .output-library-row { grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); }
  .output-library-row .output-library-path { grid-column: 1 / -1; }
  .output-library-row :deep(.el-button) { justify-self: start; }
}
@media (max-width: 520px) {
  .output-library-row { grid-template-columns: minmax(0, 1fr); }
  .output-library-row :deep(.el-button) { justify-self: start; }
}
.settings-view :deep(.reference-notes) { margin-top: 10px; }
.settings-view :deep(.reference-notes .el-collapse-item__header) { color: var(--ink); }
.reference-note-pre { max-height: 360px; overflow: auto; margin: 4px 0 8px; color: var(--muted); font: inherit; font-size: var(--fs-caption); line-height: var(--lh-loose); white-space: pre-wrap; }

/* —— 表单控件补充 —— */
.settings-view :deep(.reference-paths-input .el-textarea__inner) { min-height: 70px; resize: vertical; }
.settings-view :deep(.el-input-number) { width: 150px; }
.settings-view :deep(.settings-check .el-checkbox__label) { color: var(--text-primary); font-size: var(--fs-body-sm); font-weight: var(--fw-semibold); }
.script-style-manager { min-width: 0; }
.script-style-info { margin-bottom: 14px; }
.script-style-layout { display: grid; grid-template-columns: minmax(220px, 280px) minmax(0, 1fr); min-width: 0; min-height: 520px; border: 1px solid var(--line); border-radius: 8px; overflow: hidden; }
.script-style-sidebar { display: grid; grid-template-rows: auto minmax(0, 1fr) auto auto; align-content: start; gap: 10px; min-width: 0; padding: 14px; border-right: 1px solid var(--line); background: var(--surface); }
.script-style-sidebar-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 2px 2px 5px; color: var(--text-primary); font-size: var(--fs-body); font-weight: var(--fw-semibold); }
.script-style-menu { min-width: 0; border-right: 0; background: transparent; }
.settings-view :deep(.script-style-menu .el-menu-item) { display: flex; align-items: center; justify-content: space-between; gap: 8px; height: auto; min-height: 48px; margin-bottom: 5px; padding: 9px 10px !important; border-radius: 7px; color: var(--text-primary); line-height: var(--lh-base); white-space: normal; }
.settings-view :deep(.script-style-menu .el-menu-item:hover) { color: var(--text-primary); background: var(--pine-soft); }
.settings-view :deep(.script-style-menu .el-menu-item.is-active) { color: var(--pine); background: var(--pine-soft); }
.script-style-menu-name { flex: 1; min-width: 0; color: var(--text-primary); font-size: var(--fs-body); font-weight: var(--fw-semibold); line-height: var(--lh-tight); overflow-wrap: anywhere; }
.script-style-add { width: 100%; }
.script-style-detail { display: grid; align-content: start; gap: 18px; min-width: 0; padding: 20px; }
.script-style-detail-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 16px; padding-bottom: 14px; border-bottom: 1px solid var(--line); }
.script-style-detail-head h3 { margin: 0; color: var(--text-primary); font-size: var(--fs-title-lg); font-weight: var(--fw-semibold); line-height: var(--lh-tight); }
.script-style-detail-head p { margin: 5px 0 0; color: var(--text-tertiary); font-size: var(--fs-body-sm); line-height: var(--lh-base); }
.script-style-field { display: grid; gap: 7px; min-width: 0; }
.script-style-field .form-label { margin: 0; }
.script-style-reference-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.script-style-reference-head .helper { margin: 3px 0 0; }
.script-style-reference-list { display: grid; gap: 8px; }
.script-style-reference-row { display: grid; grid-template-columns: minmax(0, 1fr) auto auto; align-items: center; gap: 8px; min-width: 0; }
.script-style-reference-actions { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.script-style-reference-empty { padding: 0; }
.script-style-reference-empty :deep(.el-empty__description) { margin-top: 6px; font-size: var(--fs-body-sm); }
.script-style-detail-actions { display: flex; justify-content: space-between; gap: 10px; padding-top: 14px; border-top: 1px solid var(--line); }
.script-style-no-selection { align-self: center; }
@media (max-width: 760px) {
  .script-style-layout { grid-template-columns: minmax(0, 1fr); }
  .script-style-sidebar { grid-template-rows: auto minmax(0, auto) auto auto; border-right: 0; border-bottom: 1px solid var(--line); }
  .script-style-menu { max-height: 250px; overflow: auto; }
  .script-style-detail { padding: 15px; }
}
@media (max-width: 520px) {
  .script-style-reference-row { grid-template-columns: minmax(0, 1fr) auto; }
  .script-style-reference-row :deep(.el-tag) { grid-column: 1; justify-self: start; }
  .script-style-reference-row :deep(.el-button) { grid-column: 2; grid-row: 1 / span 2; }
  .script-style-reference-head { align-items: flex-start; flex-direction: column; }
}
</style>

<style>
/* —— 传送门弹层(el-select 下拉 / ElMessageBox)的主题令牌 —— */
.settings-theme-popper,
.settings-profile-remove-confirm {
  --el-color-primary: var(--pine);
  --el-color-primary-light-9: var(--pine-soft);
  --el-color-danger: var(--danger);
  --el-color-danger-light-9: var(--danger-soft);
  --el-color-warning: var(--warning);
  --el-color-warning-light-9: var(--warning-soft);
  --el-color-success: var(--success);
  --el-color-success-light-9: var(--success-soft);
  --el-color-info: var(--pine);
  --el-color-info-light-9: var(--pine-soft);
  --el-text-color-primary: var(--text-primary);
  --el-text-color-regular: var(--text-secondary);
  --el-text-color-placeholder: var(--text-placeholder);
  --el-border-color: var(--line);
  --el-bg-color: var(--paper);
  --el-fill-color-blank: var(--paper);
  --el-font-size-base: var(--fs-body);
}
.settings-profile-remove-confirm .el-message-box__title { font-size: var(--fs-title-lg); font-weight: var(--fw-semibold); }
.settings-profile-remove-confirm .el-message-box__message { color: var(--text-primary); font-size: var(--fs-body); line-height: var(--lh-base); }
</style>
