<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElAlert, ElButton, ElMessageBox, ElOption, ElSelect, ElTag } from 'element-plus'
import 'element-plus/es/components/alert/style/css'
import 'element-plus/es/components/button/style/css'
import 'element-plus/es/components/message-box/style/css'
import 'element-plus/es/components/select/style/css'
import 'element-plus/es/components/tag/style/css'
import { ApiError, api } from '../api/client'
import doubaoLogo from '../assets/doubao-logo.jpg'
import type { LocalDoubaoLoginState, LocalDoubaoModel, LocalDoubaoModelsResponse, LocalDoubaoStatus } from '../api/types'

const status = ref<LocalDoubaoStatus | null>(null)
const loginState = ref<LocalDoubaoLoginState | null>(null)
const models = ref<LocalDoubaoModel[]>([])
const selectedModelId = ref('')
const savedModelId = ref<string | null>(null)
const cliDefaultModelId = ref<string | null>(null)
const selectionValid = ref(true)
const loading = ref(true)
const modelLoading = ref(false)
const loginLoading = ref(false)
const logoutLoading = ref(false)
const savingModel = ref(false)
const error = ref('')
const notice = ref('')
let pollTimer: number | null = null

const isReady = computed(() => status.value?.status === 'ready')
const isLoginPending = computed(() => loginState.value?.status === 'starting' || loginState.value?.status === 'awaiting_scan')
const qrUrl = computed(() => loginState.value?.qr_available ? api.localDoubaoLoginQrUrl(Date.now()) : '')
const statusLabel = computed(() => {
  if (!status.value) return '正在检查'
  const labels: Record<LocalDoubaoStatus['status'], string> = {
    ready: '已登录',
    not_installed: '未检测到 CLI',
    unsupported: '版本不受支持',
    not_logged_in: '未登录',
    login_unknown: '状态待确认',
  }
  return labels[status.value.status]
})
const canLogin = computed(() => status.value?.status === 'not_logged_in' || status.value?.status === 'login_unknown')

function errorMessage(cause: unknown): string {
  return cause instanceof ApiError ? cause.message : '豆包账号设置请求失败，请稍后重试。'
}

function applyModels(result: LocalDoubaoModelsResponse): void {
  models.value = result.items
  selectedModelId.value = result.selected_model_id ?? ''
  savedModelId.value = result.saved_model_id
  cliDefaultModelId.value = result.cli_default_model_id
  selectionValid.value = result.selection_valid
}

async function refreshModels(): Promise<void> {
  if (modelLoading.value) return
  modelLoading.value = true
  error.value = ''
  try {
    applyModels(await api.getLocalDoubaoModels())
  } catch (cause) {
    error.value = errorMessage(cause)
    models.value = []
  } finally {
    modelLoading.value = false
  }
}

async function refreshStatus(): Promise<void> {
  try {
    status.value = await api.getLocalDoubaoStatus()
    if (status.value.status === 'ready') await refreshModels()
    else {
      models.value = []
      selectedModelId.value = ''
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    await refreshStatus()
    loginState.value = await api.getLocalDoubaoLoginState()
    if (isLoginPending.value) scheduleLoginPoll()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

function scheduleLoginPoll(): void {
  if (pollTimer !== null) window.clearTimeout(pollTimer)
  pollTimer = window.setTimeout(() => { void pollLoginState() }, 1400)
}

async function pollLoginState(): Promise<void> {
  pollTimer = null
  try {
    loginState.value = await api.getLocalDoubaoLoginState()
    if (isLoginPending.value) scheduleLoginPoll()
    else if (loginState.value.status === 'ready') {
      notice.value = '豆包已登录，当前 CLI 默认模型已加载。'
      await refreshStatus()
    } else if (loginState.value.status === 'failed' || loginState.value.status === 'timed_out') {
      error.value = loginState.value.message
      await refreshStatus()
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  }
}

async function startLogin(): Promise<void> {
  if (!canLogin.value || loginLoading.value) return
  loginLoading.value = true
  error.value = ''
  notice.value = ''
  try {
    loginState.value = await api.startLocalDoubaoLogin()
    if (loginState.value.status === 'ready') await refreshStatus()
    else if (isLoginPending.value) scheduleLoginPoll()
    else error.value = loginState.value.message
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loginLoading.value = false
  }
}

async function cancelLogin(): Promise<void> {
  if (!isLoginPending.value || loginLoading.value) return
  loginLoading.value = true
  if (pollTimer !== null) window.clearTimeout(pollTimer)
  pollTimer = null
  try {
    loginState.value = await api.cancelLocalDoubaoLogin()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loginLoading.value = false
  }
}

async function logout(): Promise<void> {
  if (logoutLoading.value) return
  try {
    await ElMessageBox.confirm(
      '退出后，工作台将无法继续调用当前豆包 CLI 账号。若豆包 CLI 正在执行工作台任务，系统会阻止退出；请等待任务结束后重试。',
      '退出豆包登录',
      { confirmButtonText: '退出登录', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  logoutLoading.value = true
  error.value = ''
  notice.value = ''
  try {
    status.value = await api.logoutLocalDoubao()
    loginState.value = null
    models.value = []
    selectedModelId.value = ''
    notice.value = '已退出豆包登录。需要更换账号时，请重新扫码登录。'
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    logoutLoading.value = false
  }
}

async function saveModel(): Promise<void> {
  if (!selectedModelId.value || savingModel.value || !isReady.value) return
  savingModel.value = true
  error.value = ''
  notice.value = ''
  try {
    applyModels(await api.saveLocalDoubaoModel(selectedModelId.value))
    notice.value = '豆包 CLI 默认模型已保存；后续新建的本机 AI 任务将使用该模型。'
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    savingModel.value = false
  }
}

onMounted(() => { void load() })
onBeforeUnmount(() => {
  if (pollTimer !== null) window.clearTimeout(pollTimer)
})
</script>

<template>
  <section class="panel settings-section doubao-account-panel" aria-labelledby="doubao-account-title">
    <div class="panel-head">
      <div>
        <h2 id="doubao-account-title">本机 AI 智能体账号</h2>
      </div>
      <el-tag :type="isReady ? 'success' : 'info'" effect="plain">{{ statusLabel }}</el-tag>
    </div>

    <el-alert v-if="error" class="doubao-alert" type="error" :closable="false" show-icon role="alert">{{ error }}</el-alert>
    <el-alert v-if="notice" class="doubao-alert" type="success" :closable="false" show-icon role="status">{{ notice }}</el-alert>

    <p v-if="loading" class="helper" role="status">正在检查豆包 CLI 与登录状态…</p>
    <template v-else>
      <div class="doubao-account-card">
        <img :src="doubaoLogo" class="doubao-account-logo" alt="" aria-hidden="true">
        <div class="doubao-account-copy">
          <strong>豆包桌面 App 账号</strong>
        </div>
        <div class="doubao-account-actions">
          <el-button v-if="isReady" :disabled="logoutLoading || modelLoading" @click="refreshStatus">刷新状态</el-button>
          <el-button v-if="canLogin" type="primary" :loading="loginLoading" @click="startLogin">扫码登录</el-button>
          <el-button v-if="isLoginPending" :disabled="loginLoading" @click="cancelLogin">取消登录</el-button>
          <el-button v-if="isReady" type="danger" plain :loading="logoutLoading" @click="logout">退出登录</el-button>
        </div>
      </div>

      <div v-if="isLoginPending" class="doubao-qr-area" aria-live="polite">
        <img v-if="loginState?.qr_available" :src="qrUrl" alt="豆包 CLI 登录二维码" class="doubao-qr-image">
        <div v-else class="doubao-qr-placeholder">正在生成登录二维码…</div>
        <p>{{ loginState?.message || '请使用豆包 App 扫码并确认登录。' }}</p>
        <p class="helper">扫码后请在豆包 App 中完成确认，工作台会自动检测登录结果。</p>
      </div>
      <section class="doubao-model-config" aria-labelledby="doubao-model-title">
        <div class="doubao-model-head">
          <div>
            <h3 id="doubao-model-title">豆包 CLI 模型配置</h3>
            <p class="helper">从当前账号的 CLI 模型列表选择工作台默认模型；未保存时沿用 CLI 标记的默认模型。</p>
          </div>
          <el-button :disabled="!isReady || modelLoading" :loading="modelLoading" @click="refreshModels">刷新模型列表</el-button>
        </div>
        <div class="doubao-model-select-row">
          <label class="form-label" for="doubao-model-select">工作台默认执行模型</label>
          <el-select
            id="doubao-model-select"
            v-model="selectedModelId"
            class="doubao-model-select"
            popper-class="settings-theme-popper"
            :disabled="!isReady || modelLoading || models.length === 0"
            placeholder="请先登录并读取模型列表"
          >
            <el-option v-for="model in models" :key="model.id" :label="`${model.name}${model.is_default ? ' · CLI 默认' : ''}`" :value="model.id">
              <span>{{ model.name }}<small v-if="model.is_default" class="doubao-default-label">CLI 默认</small></span>
              <small class="doubao-model-id">{{ model.id }}</small>
            </el-option>
          </el-select>
          <el-button type="primary" :disabled="!isReady || !selectedModelId || savingModel" :loading="savingModel" @click="saveModel">
            {{ savingModel ? '正在保存…' : '保存默认模型' }}
          </el-button>
        </div>
        <el-alert v-if="isReady && !selectionValid" class="doubao-alert" type="warning" :closable="false" show-icon role="alert">
          已保存的模型在当前登录账号中不可用。请选择当前账号支持的模型并保存后，才能执行豆包 AI 任务。
        </el-alert>
        <p v-else-if="isReady && savedModelId" class="helper doubao-model-current">当前已保存：{{ models.find((item) => item.id === savedModelId)?.name || savedModelId }}（{{ savedModelId }}）</p>
        <p v-else-if="isReady && cliDefaultModelId" class="helper doubao-model-current">当前使用 CLI 默认模型：{{ models.find((item) => item.id === cliDefaultModelId)?.name || cliDefaultModelId }}（{{ cliDefaultModelId }}）</p>
      </section>
    </template>
  </section>
</template>

<style scoped>
.doubao-account-panel { min-width: 0; }
.doubao-alert { margin-top: 10px; }
.doubao-account-card { display: grid; grid-template-columns: 56px minmax(0, 1fr) auto; align-items: center; gap: 16px; min-width: 0; margin-top: 14px; padding: 16px; border: 1px solid var(--line); border-radius: 12px; background: var(--paper-2); }
.doubao-account-logo { display: block; width: 56px; height: 56px; border: 1px solid var(--line); border-radius: 12px; background: var(--paper); object-fit: cover; }
.doubao-account-copy { min-width: 0; }
.doubao-account-copy strong { color: var(--text-primary); font-size: var(--fs-title-md); font-weight: var(--fw-semibold); }
.doubao-model-current { color: var(--text-tertiary); font-size: var(--fs-body-sm); }
.doubao-account-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; }
.doubao-account-actions :deep(.el-button) { margin-left: 0; }
.doubao-qr-area { display: grid; justify-items: center; gap: 8px; margin-top: 12px; padding: 16px; border: 1px dashed var(--line); border-radius: 9px; text-align: center; }
.doubao-qr-area p { margin: 0; color: var(--text-secondary); font-size: var(--fs-body-sm); }
.doubao-qr-image { width: min(220px, 100%); aspect-ratio: 1; object-fit: contain; border: 1px solid var(--line); border-radius: 8px; background: var(--paper); }
.doubao-qr-placeholder { display: grid; place-items: center; width: 180px; aspect-ratio: 1; border-radius: 8px; background: var(--paper-2); color: var(--text-tertiary); font-size: var(--fs-body-sm); }
.doubao-model-config { margin-top: 16px; padding: 14px; border: 1px solid var(--line); border-radius: 9px; background: var(--paper); }
.doubao-model-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.doubao-model-head h3 { margin: 0; color: var(--text-primary); font-size: var(--fs-title-sm); font-weight: var(--fw-semibold); }
.doubao-model-head p { margin: 5px 0 0; }
.doubao-model-select-row { display: grid; grid-template-columns: minmax(130px, 0.32fr) minmax(0, 1fr) auto; align-items: center; gap: 10px; margin-top: 14px; }
.doubao-model-select-row .form-label { margin: 0; }
.doubao-model-select { width: 100%; }
.doubao-default-label { margin-left: 8px; color: var(--text-tertiary); }
.doubao-model-id { display: block; overflow: hidden; color: var(--text-tertiary); font-size: var(--fs-caption); text-overflow: ellipsis; }
.doubao-model-current { margin: 8px 0 0; overflow-wrap: anywhere; }
@media (max-width: 1400px) {
  .doubao-model-select-row { grid-template-columns: 1fr; }
  .doubao-model-select-row :deep(.el-button) { justify-self: start; }
}
@media (max-width: 720px) {
  .doubao-account-card { grid-template-columns: 48px minmax(0, 1fr); align-items: start; gap: 10px 12px; }
  .doubao-account-logo { grid-row: 1 / span 2; width: 48px; height: 48px; }
  .doubao-account-copy, .doubao-account-actions { grid-column: 2; }
  .doubao-account-actions { justify-content: flex-start; }
  .doubao-model-head { flex-direction: column; }
}
</style>
