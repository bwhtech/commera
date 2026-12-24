<script>
import { createBulkBatchState } from '../data/giftCards'

// Persists in-flight, disconnected, or undownloaded batches across modal close and reopen.
const pendingBatch = createBulkBatchState()
</script>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import {
  Alert,
  Button,
  DatePicker,
  Dialog,
  FormControl,
  LoadingText,
  Progress,
  Select,
  Switch,
  TabButtons,
  Textarea,
  toast,
} from 'frappe-ui'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { bootValue } from '../data/boot'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import {
  BULK_CSV_SAMPLE,
  MAX_BULK_COUNT,
  buildBulkGeneratePayload,
  bulkProgressPercent,
  compactMaskedCode,
  getCurrencyOptions,
  isExpiredBulkJobError,
  parseGiftCardCsvPreview,
  triggerCsvDownload,
  validateBulkGenerateDraft,
  validateCsvImportDraft,
} from '../data/giftCards'
import { count, moneyIn } from '../data/format'
import { __ } from '../data/translation'
import { giftCardRoute } from '../ia/routes'

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['completed'])

const mode = ref('generate')
const modeOptions = [
  { label: __('Generate batch'), value: 'generate' },
  { label: __('Import CSV'), value: 'import' },
]

const defaultCurrency = bootValue('currency', 'INR')
const currencyOptions = computed(() => getCurrencyOptions())
const settingsRequest = useAdminRead('gift_cards.get_gift_card_settings', { quiet: true })

const offsetAccountOptions = computed(() => {
  const options = settingsRequest.data?.options?.offset_accounts ?? []
  return [{ label: __('Default (Temporary Opening)'), value: '' }, ...options]
})

function blankGenerateDraft() {
  return {
    count: '10',
    initialValue: '',
    currency: defaultCurrency,
    codePrefix: '',
    expiresOn: '',
    note: '',
    postGl: Boolean(settingsRequest.data?.post_gl_on_manual_issue ?? true),
  }
}

function blankImportDraft() {
  return {
    csvContent: '',
    fileName: '',
    postGl: Boolean(settingsRequest.data?.post_gl_on_manual_issue ?? true),
    offsetAccount: '',
  }
}

const generateDraft = reactive(blankGenerateDraft())
const importDraft = reactive(blankImportDraft())
const postGlTouched = reactive({ generate: false, import: false })
const errors = ref({})
const fileInput = ref(null)
const showCodePrefix = ref(false)
const showExpirationDate = ref(false)
const showInternalNote = ref(false)

const { result, downloadConsumed, activeJobToken, pollDisconnectError, jobFailedError, jobExpired } = pendingBatch
const polling = ref(false)
const confirmingDiscardCsv = ref(false)
let pollTimer = null
let pollRunId = 0

const bulkAction = useAdminAction('gift_cards.bulk_issue_gift_cards')
const jobRequest = useAdminRead('gift_cards.get_bulk_gift_card_job', { immediate: false, quiet: true })
const downloadAction = useAdminAction('gift_cards.download_bulk_gift_card_csv')

const csvPreview = computed(() => parseGiftCardCsvPreview(importDraft.csvContent))
const isBusy = computed(() => bulkAction.loading || polling.value)
const progressPercent = computed(() => bulkProgressPercent(result.value))
const hasUndownloadedCsv = computed(() => pendingBatch.hasUndownloadedCsv())

const batchTotalPreview = computed(() => {
  const n = Number(generateDraft.count)
  const value = Number(generateDraft.initialValue)
  if (!Number.isInteger(n) || n <= 0 || !Number.isFinite(value) || value <= 0) return null
  return Math.round(n * value * 100) / 100
})

const dialogTitle = computed(() => {
  if (result.value?.status === 'completed') {
    return result.value.mode === 'import'
      ? __('CSV import complete')
      : __('Gift card batch generated')
  }
  return __('Bulk issue gift cards')
})

function stopPolling() {
  pollRunId += 1
  if (pollTimer) {
    clearTimeout(pollTimer)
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
  showCodePrefix.value = false
  showExpirationDate.value = false
  showInternalNote.value = false
  errors.value = {}
  pendingBatch.clear()
}

function requestStartAnotherBatch() {
  if (hasUndownloadedCsv.value) {
    confirmingDiscardCsv.value = true
    return
  }
  resetAll()
}

watch(
  () => settingsRequest.data?.post_gl_on_manual_issue,
  (settingValue) => {
    if (settingValue === undefined || !open.value) return
    const defaultPostGl = Boolean(settingValue)
    if (!postGlTouched.generate) generateDraft.postGl = defaultPostGl
    if (!postGlTouched.import) importDraft.postGl = defaultPostGl
  },
)

watch(open, (isOpen) => {
  confirmingDiscardCsv.value = false
  if (isOpen) {
    settingsRequest.reload()
    if (pendingBatch.hasPending()) {
      if (pendingBatch.shouldResumePolling()) {
        pollJob(activeJobToken.value, { immediate: true })
      }
      return
    }
    mode.value = 'generate'
    resetAll()
  } else {
    stopPolling()
    if (!pendingBatch.hasPending()) {
      pendingBatch.clear()
    }
  }
})

watch(mode, () => {
  errors.value = {}
})

onMounted(() => {
  if (open.value && pendingBatch.shouldResumePolling()) {
    pollJob(activeJobToken.value, { immediate: true })
  }
})

onBeforeUnmount(stopPolling)

async function pollJob(jobToken, { immediate = false } = {}) {
  stopPolling()
  activeJobToken.value = jobToken
  pollDisconnectError.value = ''
  jobFailedError.value = ''
  jobExpired.value = false
  polling.value = true
  const runId = pollRunId

  async function tick() {
    if (runId !== pollRunId) return
    try {
      const state = await jobRequest.submit({ job_token: jobToken })
      if (runId !== pollRunId) return
      if (state) {
        result.value = state
        if (state.status === 'completed') {
          activeJobToken.value = null
          stopPolling()
          emit('completed', state)
          return
        }
        if (state.status === 'failed') {
          activeJobToken.value = null
          stopPolling()
          jobFailedError.value = state.error || __('Bulk gift card job failed.')
          return
        }
      }
      pollTimer = setTimeout(tick, 1200)
    } catch (error) {
      if (runId !== pollRunId) return
      stopPolling()
      if (isExpiredBulkJobError(error)) {
        activeJobToken.value = null
        pollDisconnectError.value = ''
        jobExpired.value = true
        emit('completed', null)
        return
      }
      // Keep activeJobToken so the merchant can reconnect without starting a duplicate batch.
      pollDisconnectError.value = errorMessage(error)
    }
  }

  if (immediate) {
    tick()
  } else {
    pollTimer = setTimeout(tick, 1200)
  }
}

function reconnectToBatch() {
  if (!activeJobToken.value) return
  pollJob(activeJobToken.value, { immediate: true })
}

async function submitGenerate() {
  const nextErrors = validateBulkGenerateDraft(generateDraft)
  errors.value = nextErrors
  if (Object.keys(nextErrors).length) return

  pollDisconnectError.value = ''
  jobFailedError.value = ''
  jobExpired.value = false
  confirmingDiscardCsv.value = false
  const ok = await trySubmit(bulkAction, buildBulkGeneratePayload(generateDraft))
  if (!ok || !bulkAction.data) return

  result.value = bulkAction.data
  downloadConsumed.value = false
  if (bulkAction.data.status === 'queued' || bulkAction.data.status === 'running') {
    pollJob(bulkAction.data.job_token)
  } else if (bulkAction.data.status === 'completed') {
    emit('completed', bulkAction.data)
  }
}

async function submitImport() {
  const nextErrors = validateCsvImportDraft(importDraft)
  errors.value = nextErrors
  if (Object.keys(nextErrors).length) return

  pollDisconnectError.value = ''
  jobFailedError.value = ''
  jobExpired.value = false
  confirmingDiscardCsv.value = false
  const ok = await trySubmit(bulkAction, {
    mode: 'import',
    csv_content: importDraft.csvContent,
    post_gl: importDraft.postGl ? 1 : 0,
    offset_account: importDraft.postGl && importDraft.offsetAccount ? importDraft.offsetAccount : undefined,
  })
  if (!ok || !bulkAction.data) return

  result.value = bulkAction.data
  if (bulkAction.data.status === 'queued' || bulkAction.data.status === 'running') {
    pollJob(bulkAction.data.job_token)
  } else if (bulkAction.data.created_count > 0) {
    emit('completed', bulkAction.data)
  }
}

async function handleSubmit() {
  if (isBusy.value) return
  if (mode.value === 'import') {
    await submitImport()
  } else {
    await submitGenerate()
  }
}

async function downloadGeneratedCsv() {
  if (!result.value?.download_token || downloadConsumed.value || downloadAction.loading) return
  const ok = await trySubmit(downloadAction, { download_token: result.value.download_token })
  if (!ok || !downloadAction.data?.csv) return
  triggerCsvDownload(downloadAction.data.csv, downloadAction.data.filename)
  downloadConsumed.value = true
  confirmingDiscardCsv.value = false
  toast.success(__('Gift card CSV downloaded'))
}

function downloadSampleCsv() {
  triggerCsvDownload(BULK_CSV_SAMPLE, 'gift-card-import-template.csv')
}

async function onCsvFilePicked(event) {
  const file = event?.target?.files?.[0]
  if (event?.target) event.target.value = ''
  if (!file) return
  importDraft.fileName = file.name
  importDraft.csvContent = await file.text()
  errors.value = {}
}

function clearCsvFile() {
  importDraft.fileName = ''
  importDraft.csvContent = ''
  errors.value = {}
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="lg" :dismissible="!bulkAction.loading">
    <template #default>
      <div v-if="polling && result" class="space-y-4 py-4">
        <LoadingText
          :text="
            result.mode === 'import'
              ? __('Importing gift cards in the background…')
              : __('Generating gift cards in the background…')
          "
        />
        <Progress
          v-if="progressPercent !== null"
          :value="progressPercent"
          size="md"
          hint
        />
        <p class="text-sm text-ink-gray-6">
          {{ __('You can close this dialog while it runs and reopen Bulk issue anytime.') }}
        </p>
      </div>

      <div v-else-if="jobExpired" class="space-y-4 py-2">
        <Alert
          theme="amber"
          :title="__('Batch status expired')"
          :description="__('We can no longer show this batch\'s progress. Created cards remain in your gift card list.')"
        />
      </div>

      <div v-else-if="pollDisconnectError && activeJobToken" class="space-y-4 py-2">
        <Alert
          theme="amber"
          :title="__('Connection lost while checking batch')"
          :description="pollDisconnectError"
        />
        <p class="text-sm text-ink-gray-6">
          {{ __('Your batch may still be running in the background. Reconnect to check its status before starting another batch.') }}
        </p>
      </div>

      <div v-else-if="jobFailedError" class="space-y-4 py-2">
        <Alert theme="red" :title="__('Could not complete bulk job')" :description="jobFailedError" />
      </div>

      <div v-else-if="result?.status === 'completed' && result.mode === 'generate'" class="space-y-4">
        <Alert
          theme="amber"
          :title="__('Download your CSV now')"
          :description="__('For security, this CSV of full gift card codes can be downloaded only once. Once downloaded or after 15 minutes, the codes are deleted and cannot be retrieved again.')"
        />

        <div class="rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="text-base-medium text-ink-gray-9">
                {{ __('{0} gift cards generated', [count(result.created_count)]) }}
              </p>
              <p class="mt-0.5 text-sm tabular-nums text-ink-gray-6">
                {{ __('Total value: {0}', [moneyIn(result.total_amount, result.currency)]) }}
              </p>
            </div>
            <Button
              v-if="!downloadConsumed"
              variant="solid"
              theme="gray"
              icon-left="lucide-download"
              :label="__('Download CSV')"
              :loading="downloadAction.loading"
              @click="downloadGeneratedCsv"
            />
            <span v-else class="inline-flex items-center gap-1.5 text-sm font-medium text-ink-green-6">
              <span class="lucide-circle-check size-4" aria-hidden="true" />
              <span>{{ __('CSV downloaded and cleared') }}</span>
            </span>
          </div>
        </div>

        <dl class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1 px-4 text-sm">
          <div class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Cards created') }}</dt>
            <dd class="font-medium tabular-nums text-ink-gray-9">{{ count(result.created_count) }}</dd>
          </div>
          <div v-if="result.journal_entry" class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Journal Entry') }}</dt>
            <dd>
              <a
                :href="erpnextLink('Journal Entry', result.journal_entry)"
                target="_blank"
                rel="noopener"
                class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
              >
                <span>{{ result.journal_entry }}</span>
                <span class="lucide-arrow-up-right size-3.5 text-ink-gray-5" aria-hidden="true" />
              </a>
            </dd>
          </div>
        </dl>

        <div
          v-if="confirmingDiscardCsv && hasUndownloadedCsv"
          class="space-y-3 rounded-5 border border-outline-amber-2 bg-surface-amber-1 p-3.5"
          role="alert"
        >
          <p class="text-sm text-ink-amber-7">
            {{ __("You haven't downloaded the one-time CSV of codes yet. Starting another batch clears access to it.") }}
          </p>
          <div class="flex flex-wrap items-center justify-end gap-2">
            <Button
              variant="subtle"
              theme="red"
              size="sm"
              :label="__('Discard and start new')"
              @click="resetAll"
            />
            <Button
              variant="solid"
              theme="gray"
              size="sm"
              icon-left="lucide-download"
              :label="__('Download CSV')"
              :loading="downloadAction.loading"
              @click="downloadGeneratedCsv"
            />
          </div>
        </div>
      </div>

      <div v-else-if="result?.status === 'completed' && result.mode === 'import'" class="space-y-4">
        <div class="grid gap-3 sm:grid-cols-3">
          <div class="rounded-5 border border-outline-gray-1 p-3">
            <p class="text-xs text-ink-gray-5">{{ __('Imported') }}</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
              {{ count(result.created_count) }}
            </p>
          </div>
          <div class="rounded-5 border border-outline-gray-1 p-3">
            <p class="text-xs text-ink-gray-5">{{ __('Skipped') }}</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
              {{ count(result.skipped_count) }}
            </p>
          </div>
          <div class="rounded-5 border border-outline-gray-1 p-3">
            <p class="text-xs text-ink-gray-5">{{ __('Imported balance') }}</p>
            <p class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
              {{ moneyIn(result.total_amount, result.currency) }}
            </p>
          </div>
        </div>

        <div
          v-if="result.journal_entry"
          class="flex items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-4 py-2.5 text-sm"
        >
          <span class="text-ink-gray-6">{{ __('Opening Journal Entry') }}</span>
          <a
            :href="erpnextLink('Journal Entry', result.journal_entry)"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
          >
            <span>{{ result.journal_entry }}</span>
            <span class="lucide-arrow-up-right size-3.5 text-ink-gray-5" aria-hidden="true" />
          </a>
        </div>

        <div v-if="result.errors?.length" class="overflow-hidden rounded-5 border border-outline-gray-2">
          <div class="border-b border-outline-gray-1 bg-surface-gray-1 px-3.5 py-2 text-xs font-medium text-ink-gray-7">
            {{ __('Skipped rows ({0})', [count(result.errors.length)]) }}
          </div>
          <div class="max-h-52 overflow-y-auto">
            <table class="w-full text-sm">
              <tbody class="divide-y divide-outline-gray-1">
                <tr v-for="entry in result.errors" :key="`${entry.row}-${entry.message}`">
                  <td class="w-20 whitespace-nowrap px-3.5 py-2 tabular-nums text-ink-gray-5">
                    {{ __('Row {0}', [entry.row]) }}
                  </td>
                  <td class="px-3.5 py-2 text-ink-red-7">{{ entry.message }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>

        <div v-if="result.gift_cards?.length" class="overflow-hidden rounded-5 border border-outline-gray-1">
          <div class="border-b border-outline-gray-1 bg-surface-gray-1 px-3.5 py-2 text-xs font-medium text-ink-gray-7">
            {{ __('Imported gift cards') }}
          </div>
          <div class="max-h-44 overflow-y-auto divide-y divide-outline-gray-1">
            <router-link
              v-for="card in result.gift_cards.slice(0, 20)"
              :key="card.name"
              :to="giftCardRoute(card.name)"
              class="flex items-center justify-between gap-3 px-3.5 py-2 text-sm hover:bg-surface-gray-1"
              @click="open = false"
            >
              <span class="font-medium tabular-nums text-ink-gray-9" dir="ltr">{{ compactMaskedCode(card) }}</span>
              <span class="tabular-nums text-ink-gray-7">{{ moneyIn(card.balance, card.currency) }}</span>
            </router-link>
          </div>
        </div>
      </div>

      <form v-else id="bulk-gift-card-form" class="-mb-2 space-y-4" @submit.prevent="handleSubmit">
        <TabButtons v-model="mode" :options="modeOptions" fluid />

        <template v-if="mode === 'generate'">
          <div class="grid grid-cols-[minmax(0,1fr)_6.5rem] gap-3 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_7.5rem] sm:gap-4">
            <!-- min-w-0 keeps inputs inside their grid tracks so helper text stays on one line. -->
            <div class="col-span-2 min-w-0 sm:col-span-1">
              <FormControl
                v-model="generateDraft.count"
                type="number"
                inputmode="numeric"
                min="1"
                :max="MAX_BULK_COUNT"
                step="1"
                required
                :label="__('Number of cards')"
                :description="__('Max {0} per batch.', [count(MAX_BULK_COUNT)])"
                :error="errors.count"
              />
            </div>
            <div class="min-w-0">
              <FormControl
                v-model="generateDraft.initialValue"
                type="number"
                inputmode="decimal"
                min="0.01"
                step="0.01"
                required
                :label="__('Value per card')"
                :placeholder="__('e.g. 500')"
                :error="errors.initialValue"
              />
            </div>
            <div class="min-w-0">
              <Select
                v-model="generateDraft.currency"
                class="w-full"
                :label="__('Currency')"
                :options="currencyOptions"
              />
            </div>
          </div>

          <div
            v-if="showCodePrefix || showExpirationDate"
            :class="showCodePrefix && showExpirationDate ? 'grid gap-4 sm:grid-cols-[repeat(2,minmax(0,1fr))]' : 'space-y-4'"
          >
            <div v-if="showCodePrefix" class="min-w-0">
              <FormControl
                v-model="generateDraft.codePrefix"
                type="text"
                dir="ltr"
                :label="__('Code prefix (optional)')"
                :placeholder="__('e.g. CORP')"
                :description="__('Up to 8 letters or numbers.')"
                :error="errors.codePrefix"
              />
            </div>
            <div v-if="showExpirationDate" class="min-w-0">
              <DatePicker
                v-model="generateDraft.expiresOn"
                :label="__('Expiration date (optional)')"
                :description="__('Defaults to store expiration policy.')"
              />
            </div>
          </div>

          <Textarea
            v-if="showInternalNote"
            v-model="generateDraft.note"
            :rows="2"
            :label="__('Internal note (optional)')"
            :placeholder="__('e.g. Corporate holiday gifting campaign')"
          />

          <div
            v-if="!showCodePrefix || !showExpirationDate || !showInternalNote"
            class="flex flex-wrap items-center gap-2"
          >
            <Button
              v-if="!showCodePrefix"
              variant="subtle"
              theme="gray"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Code prefix')"
              @click="showCodePrefix = true"
            />
            <Button
              v-if="!showExpirationDate"
              variant="subtle"
              theme="gray"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Expiration date')"
              @click="showExpirationDate = true"
            />
            <Button
              v-if="!showInternalNote"
              variant="subtle"
              theme="gray"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Internal note')"
              @click="showInternalNote = true"
            />
          </div>

          <div class="flex items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-3.5 py-3">
            <div class="min-w-0">
              <p class="text-sm font-medium text-ink-gray-8">{{ __('Record in accounts') }}</p>
              <p class="text-xs text-ink-gray-5">
                {{
                  batchTotalPreview
                    ? __('Posts one journal entry for {0}.', [moneyIn(batchTotalPreview, generateDraft.currency)])
                    : __('Posts one journal entry for the batch total.')
                }}
              </p>
            </div>
            <Switch
              v-model="generateDraft.postGl"
              size="sm"
              :aria-label="__('Record in accounts')"
              @update:model-value="postGlTouched.generate = true"
            />
          </div>
        </template>

        <template v-else>
          <div class="flex flex-wrap items-center justify-between gap-2 rounded-5 border border-outline-gray-1 bg-surface-gray-1 px-3.5 py-3">
            <div class="min-w-0">
              <p class="text-sm font-medium text-ink-gray-8">
                {{ importDraft.fileName || __('Upload a CSV file or paste rows below') }}
              </p>
              <p class="text-xs text-ink-gray-5">
                {{ __('Required columns: code and balance. Optional: currency, initial_value, customer, recipient_email, recipient_name, expires_on, and note.') }}
              </p>
            </div>
            <div class="flex shrink-0 flex-wrap items-center gap-2">
              <input
                ref="fileInput"
                type="file"
                accept=".csv,text/csv"
                class="sr-only"
                @change="onCsvFilePicked"
              />
              <Button
                variant="subtle"
                theme="gray"
                size="sm"
                icon-left="lucide-upload"
                :label="__('Choose CSV')"
                @click="fileInput?.click()"
              />
              <Button
                variant="ghost"
                theme="gray"
                size="sm"
                icon-left="lucide-file-down"
                :label="__('Sample CSV')"
                @click="downloadSampleCsv"
              />
              <Button
                v-if="importDraft.csvContent"
                variant="ghost"
                theme="red"
                size="sm"
                :label="__('Clear')"
                @click="clearCsvFile"
              />
            </div>
          </div>

          <div>
            <div class="mb-1.5 flex items-center justify-between gap-2">
              <label for="bulk-gc-csv" class="text-sm leading-tighter text-ink-gray-6">
                {{ __('CSV content') }}
              </label>
              <span v-if="importDraft.csvContent.trim()" class="text-xs tabular-nums text-ink-gray-5">
                {{
                  csvPreview.missingColumns.length
                    ? __('Missing required columns: {0}', [csvPreview.missingColumns.join(', ')])
                    : __('{0} rows detected', [count(csvPreview.rowCount)])
                }}
              </span>
            </div>
            <Textarea
              id="bulk-gc-csv"
              v-model="importDraft.csvContent"
              dir="ltr"
              class="font-mono"
              :rows="6"
              :placeholder="BULK_CSV_SAMPLE"
            />
            <p v-if="errors.csvContent" class="mt-1 text-xs text-ink-red-7" role="alert">
              {{ errors.csvContent }}
            </p>
          </div>

          <div class="space-y-3 rounded-5 border border-outline-gray-1 px-3.5 py-3">
            <div class="flex items-center justify-between gap-3">
              <div class="min-w-0">
                <p class="text-sm font-medium text-ink-gray-8">{{ __('Post opening Journal Entry') }}</p>
                <p class="text-xs text-ink-gray-5">
                  {{ __('Credits Gift Card Liability for the sum of imported remaining balances.') }}
                </p>
              </div>
              <Switch
                v-model="importDraft.postGl"
                size="sm"
                :aria-label="__('Post opening Journal Entry')"
                @update:model-value="postGlTouched.import = true"
              />
            </div>

            <div v-if="importDraft.postGl" class="border-t border-outline-gray-1 pt-3">
              <Select
                v-model="importDraft.offsetAccount"
                class="w-full"
                :label="__('Debit offset account')"
                :options="offsetAccountOptions"
              />
            </div>
          </div>
        </template>
      </form>
    </template>

    <template #actions>
      <div
        v-if="polling && result"
        class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"
      >
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Close')"
          @click="open = false"
        />
      </div>

      <div
        v-else-if="jobExpired"
        class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"
      >
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Close')"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          :label="__('Start another batch')"
          @click="resetAll"
        />
      </div>

      <div
        v-else-if="pollDisconnectError && activeJobToken"
        class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"
      >
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Close')"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          icon-left="lucide-refresh-cw"
          :label="__('Reconnect to batch')"
          @click="reconnectToBatch"
        />
      </div>

      <div
        v-else-if="result?.status === 'completed' || jobFailedError"
        class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end"
      >
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Start another batch')"
          :disabled="confirmingDiscardCsv"
          @click="requestStartAnotherBatch"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          :label="__('Done')"
          @click="open = false"
        />
      </div>

      <div v-else class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Cancel')"
          :disabled="isBusy"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          type="submit"
          form="bulk-gift-card-form"
          :label="mode === 'import' ? __('Import gift cards') : __('Generate batch')"
          :loading="isBusy"
          :disabled="isBusy"
        />
      </div>
    </template>
  </Dialog>
</template>
