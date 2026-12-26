import { computed, reactive, ref } from 'vue'
import { errorMessage } from './errors.js'
import { __ } from './translation.js'

export const MAX_BULK_COUNT = 1000
export const MAX_CODE_PREFIX_LENGTH = 8
export const BULK_POLL_INTERVAL_MS = 1200

export const BULK_CSV_SAMPLE = [
  'code,balance,currency,initial_value,customer,recipient_email,recipient_name,expires_on,note',
  'SHOP-2026-1001,75.00,INR,100.00,,alex@example.com,Alex,2027-12-31,Migrated from Shopify',
].join('\r\n')

const CSV_CODE_HEADERS = new Set(['code', 'gift_card_code', 'card_code'])
const CSV_BALANCE_HEADERS = new Set(['balance', 'remaining_balance', 'current_balance', 'amount'])

// Retains queued, disconnected, or unconfirmed CSV batches across modal close and reopen.
export function createBulkBatchState() {
  const result = ref(null)
  const activeJobToken = ref(null)
  const pollDisconnectError = ref('')
  const jobFailedError = ref('')
  const jobExpired = ref(false)
  const csvDownloaded = ref(false)
  const csvCleared = ref(false)

  function hasUnclearedCsv() {
    return Boolean(
      result.value?.status === 'completed' &&
        result.value?.mode === 'generate' &&
        result.value?.download_token &&
        !csvCleared.value,
    )
  }

  function hasPending() {
    return Boolean(activeJobToken.value || hasUnclearedCsv())
  }

  function shouldResumePolling() {
    return Boolean(activeJobToken.value && !pollDisconnectError.value && !jobExpired.value)
  }

  function clear() {
    result.value = null
    activeJobToken.value = null
    pollDisconnectError.value = ''
    jobFailedError.value = ''
    jobExpired.value = false
    csvDownloaded.value = false
    csvCleared.value = false
  }

  return {
    result,
    activeJobToken,
    pollDisconnectError,
    jobFailedError,
    jobExpired,
    csvDownloaded,
    csvCleared,
    hasUnclearedCsv,
    hasPending,
    shouldResumePolling,
    clear,
  }
}

export function createBulkGiftCardBatchController({
  transport,
  nextRequestKey,
  state = createBulkBatchState(),
  defaultCurrency = 'INR',
  defaultPostGl = () => true,
  schedule = (fn, ms) => setTimeout(fn, ms),
  clearSchedule = (id) => clearTimeout(id),
  downloadCsv = triggerCsvDownload,
  formatError = errorMessage,
  pollIntervalMs = BULK_POLL_INTERVAL_MS,
  onCompleted = null,
  onCsvDownloaded = null,
} = {}) {
  const mode = ref('generate')
  const errors = ref({})
  const submitting = ref(false)
  const downloading = ref(false)
  const clearingCsv = ref(false)
  // One key per batch: a retry after a lost response returns the first batch, not a second one.
  const requestKey = ref(nextRequestKey())
  const polling = ref(false)
  const confirmingDiscardCsv = ref(false)
  const postGlTouched = reactive({ generate: false, import: false })

  function blankGenerateDraft() {
    return {
      count: '10',
      initialValue: '',
      currency: defaultCurrency,
      codePrefix: '',
      expiresOn: '',
      note: '',
      postGl: Boolean(defaultPostGl()),
    }
  }

  function blankImportDraft() {
    return {
      csvContent: '',
      fileName: '',
      postGl: Boolean(defaultPostGl()),
      offsetAccount: '',
    }
  }

  const generateDraft = reactive(blankGenerateDraft())
  const importDraft = reactive(blankImportDraft())

  let pollTimer = null
  let pollRunId = 0

  const csvPreview = computed(() => parseGiftCardCsvPreview(importDraft.csvContent))
  const isBusy = computed(() => submitting.value || polling.value)
  const progressPercent = computed(() => bulkProgressPercent(state.result.value))
  const hasUnclearedCsv = computed(() => state.hasUnclearedCsv())

  const batchTotalPreview = computed(() => {
    const countValue = Number(generateDraft.count)
    const unitValue = Number(generateDraft.initialValue)
    if (!Number.isInteger(countValue) || countValue <= 0 || !Number.isFinite(unitValue) || unitValue <= 0) {
      return null
    }
    return Math.round(countValue * unitValue * 100) / 100
  })

  function stopPolling() {
    pollRunId += 1
    if (pollTimer !== null) {
      clearSchedule(pollTimer)
      pollTimer = null
    }
    polling.value = false
  }

  function resetAll() {
    stopPolling()
    confirmingDiscardCsv.value = false
    Object.assign(generateDraft, blankGenerateDraft())
    Object.assign(importDraft, blankImportDraft())
    postGlTouched.generate = false
    postGlTouched.import = false
    errors.value = {}
    requestKey.value = nextRequestKey()
    state.clear()
  }

  function setMode(nextMode) {
    if (nextMode === mode.value) return
    mode.value = nextMode
    errors.value = {}
    requestKey.value = nextRequestKey()
  }

  function syncDefaultPostGl(settingValue, isOpen) {
    if (settingValue === undefined || !isOpen) return
    const next = Boolean(settingValue)
    if (!postGlTouched.generate) generateDraft.postGl = next
    if (!postGlTouched.import) importDraft.postGl = next
  }

  function onOpen() {
    confirmingDiscardCsv.value = false
    if (state.hasPending()) {
      if (state.shouldResumePolling()) {
        return pollJob(state.activeJobToken.value, { immediate: true })
      }
      return null
    }
    mode.value = 'generate'
    resetAll()
    return null
  }

  function onClose() {
    confirmingDiscardCsv.value = false
    stopPolling()
    if (!state.hasPending()) {
      state.clear()
    }
  }

  function requestStartAnotherBatch() {
    if (hasUnclearedCsv.value) {
      confirmingDiscardCsv.value = true
      return
    }
    resetAll()
  }

  function pollJob(jobToken, { immediate = false } = {}) {
    stopPolling()
    state.activeJobToken.value = jobToken
    state.pollDisconnectError.value = ''
    state.jobFailedError.value = ''
    state.jobExpired.value = false
    polling.value = true
    const runId = pollRunId

    async function tick() {
      if (runId !== pollRunId) return
      try {
        const nextState = await transport.fetchJob(jobToken)
        if (runId !== pollRunId) return
        if (nextState) {
          state.result.value = nextState
          if (nextState.status === 'completed') {
            state.activeJobToken.value = null
            stopPolling()
            onCompleted?.(nextState)
            return
          }
          if (nextState.status === 'failed') {
            state.activeJobToken.value = null
            stopPolling()
            state.jobFailedError.value = nextState.error || __('Bulk gift card job failed.')
            return
          }
        }
        pollTimer = schedule(tick, pollIntervalMs)
      } catch (error) {
        if (runId !== pollRunId) return
        stopPolling()
        if (isExpiredBulkJobError(error)) {
          state.activeJobToken.value = null
          state.pollDisconnectError.value = ''
          state.jobExpired.value = true
          onCompleted?.(null)
          return
        }
        // Keep activeJobToken so the merchant can reconnect without starting a duplicate batch.
        state.pollDisconnectError.value = formatError(error)
      }
    }

    if (immediate) {
      return tick()
    }
    pollTimer = schedule(tick, pollIntervalMs)
    return null
  }

  function reconnect() {
    if (!state.activeJobToken.value) return null
    return pollJob(state.activeJobToken.value, { immediate: true })
  }

  async function submit() {
    if (isBusy.value) return false
    const isImport = mode.value === 'import'
    const nextErrors = isImport
      ? validateCsvImportDraft(importDraft)
      : validateBulkGenerateDraft(generateDraft)
    errors.value = nextErrors
    if (Object.keys(nextErrors).length) return false

    state.pollDisconnectError.value = ''
    state.jobFailedError.value = ''
    state.jobExpired.value = false
    confirmingDiscardCsv.value = false
    submitting.value = true
    try {
      const payload = isImport
        ? buildCsvImportPayload(importDraft)
        : buildBulkGeneratePayload(generateDraft)
      const data = await transport.submitBatch({ ...payload, request_key: requestKey.value })
      if (!data) return false
      // The server accepted this batch, so the next submit is a new one.
      requestKey.value = nextRequestKey()
      state.result.value = data
      state.csvDownloaded.value = false
      state.csvCleared.value = false
      if (data.status === 'queued' || data.status === 'running') {
        pollJob(data.job_token)
      } else if (data.status === 'completed' && (!isImport || data.created_count > 0)) {
        onCompleted?.(data)
      }
      return true
    } finally {
      submitting.value = false
    }
  }

  async function downloadGeneratedCsv() {
    const token = state.result.value?.download_token
    if (!token || state.csvCleared.value || downloading.value) return false
    downloading.value = true
    try {
      const data = await transport.downloadCsv(token)
      if (!data?.csv) return false
      downloadCsv(data.csv, data.filename)
      state.csvDownloaded.value = true
      confirmingDiscardCsv.value = false
      onCsvDownloaded?.(data)
      return true
    } finally {
      downloading.value = false
    }
  }

  async function confirmCsvSaved() {
    const token = state.result.value?.download_token
    if (!token || state.csvCleared.value || clearingCsv.value) return false
    clearingCsv.value = true
    try {
      const data = await transport.confirmCsvDownload(token)
      if (!data?.cleared) return false
      state.csvCleared.value = true
      confirmingDiscardCsv.value = false
      return true
    } finally {
      clearingCsv.value = false
    }
  }

  // An unreachable server must not trap the merchant here: the codes expire on their own.
  async function discardCsv() {
    if (clearingCsv.value) return
    await confirmCsvSaved()
    resetAll()
  }

  function downloadSampleCsv() {
    downloadCsv(BULK_CSV_SAMPLE, 'gift-card-import-template.csv')
  }

  function applyCsvFile(fileName, csvContent) {
    importDraft.fileName = fileName
    importDraft.csvContent = csvContent
    errors.value = {}
  }

  function clearCsvFile() {
    importDraft.fileName = ''
    importDraft.csvContent = ''
    errors.value = {}
  }

  return {
    mode,
    generateDraft,
    importDraft,
    postGlTouched,
    errors,
    submitting,
    downloading,
    clearingCsv,
    requestKey,
    polling,
    confirmingDiscardCsv,
    result: state.result,
    activeJobToken: state.activeJobToken,
    pollDisconnectError: state.pollDisconnectError,
    jobFailedError: state.jobFailedError,
    jobExpired: state.jobExpired,
    csvDownloaded: state.csvDownloaded,
    csvCleared: state.csvCleared,
    csvPreview,
    isBusy,
    progressPercent,
    hasUnclearedCsv,
    batchTotalPreview,
    setMode,
    syncDefaultPostGl,
    onOpen,
    onClose,
    stopPolling,
    resetAll,
    requestStartAnotherBatch,
    submit,
    reconnect,
    downloadGeneratedCsv,
    confirmCsvSaved,
    discardCsv,
    downloadSampleCsv,
    applyCsvFile,
    clearCsvFile,
  }
}

export function validateBulkGenerateDraft(draft) {
  const errors = {}
  const count = Number(draft.count)
  if (!Number.isInteger(count) || count < 1 || count > MAX_BULK_COUNT) {
    errors.count = __('Enter a whole number between 1 and {0}.', [MAX_BULK_COUNT])
  }
  const amount = Number(draft.initialValue)
  if (!Number.isFinite(amount) || amount <= 0) {
    errors.initialValue = __('Enter an initial value greater than zero.')
  }
  const rawPrefix = String(draft.codePrefix ?? '').trim()
  if (rawPrefix) {
    const cleaned = rawPrefix.replace(/[\s-]+/g, '').toUpperCase()
    if (cleaned.length > MAX_CODE_PREFIX_LENGTH) {
      errors.codePrefix = __('Code prefix cannot exceed {0} characters.', [MAX_CODE_PREFIX_LENGTH])
    } else if (!/^[A-Z0-9]+$/.test(cleaned)) {
      errors.codePrefix = __('Code prefix may contain only letters and numbers.')
    }
  }
  return errors
}

export function buildBulkGeneratePayload(draft) {
  return {
    mode: 'generate',
    count: Number(draft.count),
    initial_value: Number(draft.initialValue),
    currency: draft.currency || undefined,
    code_prefix: String(draft.codePrefix ?? '').trim() || undefined,
    expires_on: String(draft.expiresOn ?? '').trim() || undefined,
    note: String(draft.note ?? '').trim() || undefined,
    post_gl: draft.postGl ? 1 : 0,
  }
}

export function buildCsvImportPayload(draft) {
  return {
    mode: 'import',
    csv_content: draft.csvContent,
    post_gl: draft.postGl ? 1 : 0,
    offset_account: draft.postGl && draft.offsetAccount ? draft.offsetAccount : undefined,
  }
}

export function parseGiftCardCsvPreview(csvText) {
  const cleaned = String(csvText ?? '').replace(/^\uFEFF/, '')
  const lines = cleaned.split(/\r?\n/).filter((line) => line.trim() !== '')
  if (!lines.length) {
    return {
      rowCount: 0,
      headers: [],
      hasCodeColumn: false,
      hasBalanceColumn: false,
      missingColumns: ['code', 'balance'],
    }
  }
  const headers = splitCsvRow(lines[0]).map(normalizeCsvHeader)
  const hasCodeColumn = headers.some((header) => CSV_CODE_HEADERS.has(header))
  const hasBalanceColumn = headers.some((header) => CSV_BALANCE_HEADERS.has(header))
  const missingColumns = []
  if (!hasCodeColumn) missingColumns.push('code')
  if (!hasBalanceColumn) missingColumns.push('balance')
  return {
    rowCount: Math.max(lines.length - 1, 0),
    headers,
    hasCodeColumn,
    hasBalanceColumn,
    missingColumns,
  }
}

export function validateCsvImportDraft(draft) {
  const errors = {}
  const content = String(draft.csvContent ?? '').trim()
  if (!content) {
    errors.csvContent = __('Upload a CSV file or paste CSV rows to import.')
    return errors
  }
  const preview = parseGiftCardCsvPreview(content)
  if (preview.missingColumns.length) {
    errors.csvContent = __('CSV must include code and balance columns.')
    return errors
  }
  if (preview.rowCount < 1) {
    errors.csvContent = __('CSV must contain at least one gift card row.')
    return errors
  }
  if (preview.rowCount > MAX_BULK_COUNT) {
    errors.csvContent = __('CSV import cannot exceed {0} rows per upload.', [MAX_BULK_COUNT])
  }
  return errors
}

export function isExpiredBulkJobError(error) {
  if (!error) return false
  const status = Number(error.status ?? error.httpStatus ?? error.response?.status ?? 0)
  const type = String(error.exc_type ?? error.type ?? '')
  if (status === 401 || status === 403 || type === 'AuthenticationError' || type === 'PermissionError') {
    return false
  }
  if (status === 404 || type === 'DoesNotExistError') return true
  const message = String(error.message ?? (typeof error === 'string' ? error : ''))
  if (/^\s*DoesNotExistError\b/.test(message)) return true
  if (/\bsession\s+expired\b/i.test(message)) return false
  return /\b(?:expired|not\s+found)\b/i.test(message)
}

export function bulkProgressPercent(result) {
  const total = Number(result?.total || 0)
  if (total <= 0) return null
  const processed = Math.max(0, Number(result?.processed || 0))
  return Math.min(100, Math.round((processed / total) * 100))
}

export function triggerCsvDownload(csvContent, filename) {
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([csvContent], { type: 'text/csv;charset=utf-8' }))
  link.download = filename || 'gift-cards.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

function splitCsvRow(line) {
  const cells = []
  let current = ''
  let inQuotes = false
  for (let index = 0; index < line.length; index += 1) {
    const char = line[index]
    if (char === '"') {
      if (inQuotes && line[index + 1] === '"') {
        current += '"'
        index += 1
      } else {
        inQuotes = !inQuotes
      }
    } else if (char === ',' && !inQuotes) {
      cells.push(current.trim())
      current = ''
    } else {
      current += char
    }
  }
  cells.push(current.trim())
  return cells
}

function normalizeCsvHeader(header) {
  return String(header ?? '')
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '')
}
