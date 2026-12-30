<script>
import { createBulkBatchState } from '../data/bulkGiftCardBatch'

// Persists in-flight, disconnected, or unconfirmed CSV batches across modal close and reopen.
const pendingBatch = createBulkBatchState()
</script>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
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
import { newRequestKey, trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { bootValue } from '../data/boot'
import {
  BULK_CSV_SAMPLE,
  MAX_BULK_COUNT,
  createBulkGiftCardBatchController,
} from '../data/bulkGiftCardBatch'
import { erpnextLink } from '../data/erpnext'
import { compactMaskedCode, getCurrencyOptions } from '../data/giftCards'
import { count, moneyIn } from '../data/format'
import { __ } from '../data/translation'
import { giftCardRoute } from '../ia/routes'

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['completed'])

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

const bulkAction = useAdminAction('gift_cards.bulk_issue_gift_cards')
const jobRequest = useAdminRead('gift_cards.get_bulk_gift_card_job', { immediate: false, quiet: true })
const downloadAction = useAdminAction('gift_cards.download_bulk_gift_card_csv')
const confirmDownloadAction = useAdminAction('gift_cards.confirm_bulk_gift_card_csv_download')

const batch = createBulkGiftCardBatchController({
  state: pendingBatch,
  nextRequestKey: newRequestKey,
  defaultCurrency,
  defaultPostGl: () => settingsRequest.data?.post_gl_on_manual_issue ?? true,
  transport: {
    async submitBatch(payload) {
      const ok = await trySubmit(bulkAction, payload)
      return ok ? bulkAction.data : null
    },
    fetchJob(jobToken) {
      return jobRequest.submit({ job_token: jobToken })
    },
    async downloadCsv(downloadToken) {
      const ok = await trySubmit(downloadAction, { download_token: downloadToken })
      return ok ? downloadAction.data : null
    },
    async confirmCsvDownload(downloadToken) {
      const ok = await trySubmit(confirmDownloadAction, { download_token: downloadToken })
      return ok ? confirmDownloadAction.data : null
    },
  },
  onCompleted: (state) => emit('completed', state),
  onCsvDownloaded: () => toast.success(__('Gift card CSV downloaded')),
})

const {
  mode,
  generateDraft,
  importDraft,
  postGlTouched,
  errors,
  submitting,
  downloading,
  clearingCsv,
  polling,
  confirmingDiscardCsv,
  result,
  activeJobToken,
  pollDisconnectError,
  jobFailedError,
  jobExpired,
  csvDownloaded,
  csvCleared,
  csvPreview,
  isBusy,
  progressPercent,
  hasUnclearedCsv,
  batchTotalPreview,
} = batch

const fileInput = ref(null)
const showCodePrefix = ref(false)
const showExpirationDate = ref(false)
const showInternalNote = ref(false)

const journalEntries = computed(() => {
  if (result.value?.journal_entries?.length) return result.value.journal_entries
  return result.value?.journal_entry ? [result.value.journal_entry] : []
})

const dialogTitle = computed(() => {
  if (result.value?.status === 'completed') {
    return result.value.mode === 'import'
      ? __('CSV import complete')
      : __('Gift card batch generated')
  }
  return __('Bulk issue gift cards')
})

function resetOptionalFields() {
  showCodePrefix.value = false
  showExpirationDate.value = false
  showInternalNote.value = false
}

function resetAll() {
  resetOptionalFields()
  batch.resetAll()
}

function discardCsv() {
  resetOptionalFields()
  return batch.discardCsv()
}

function requestStartAnotherBatch() {
  if (!hasUnclearedCsv.value) resetOptionalFields()
  batch.requestStartAnotherBatch()
}

watch(
  () => settingsRequest.data?.post_gl_on_manual_issue,
  (settingValue) => batch.syncDefaultPostGl(settingValue, open.value),
)

watch(open, (isOpen) => {
  if (isOpen) {
    settingsRequest.reload()
    if (!pendingBatch.hasPending()) resetOptionalFields()
    batch.onOpen()
  } else {
    batch.onClose()
  }
})

onMounted(() => {
  if (open.value && pendingBatch.shouldResumePolling()) {
    batch.reconnect()
  }
})

onBeforeUnmount(batch.stopPolling)

async function onCsvFilePicked(event) {
  const file = event?.target?.files?.[0]
  if (event?.target) event.target.value = ''
  if (!file) return
  batch.applyCsvFile(file.name, await file.text())
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="lg" :dismissible="!submitting">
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
          {{ __('You can close this dialog while it runs and reopen Bulk issue or import CSV before refreshing or leaving this page.') }}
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
          v-if="!csvCleared"
          theme="amber"
          :title="__('Download your CSV now')"
          :description="__('For security, the full gift card codes stay available for up to 1 hour, or until you confirm that you saved them or clear them. After that, they cannot be retrieved again.')"
        />

        <div class="rounded-5 border border-outline-gray-2 bg-surface-gray-1 p-4">
          <div class="flex flex-wrap items-center justify-between gap-3">
            <div class="min-w-0">
              <p class="text-base-medium text-ink-gray-9">
                {{
                  result.created_count === 1
                    ? __('1 gift card generated')
                    : __('{0} gift cards generated', [count(result.created_count)])
                }}
              </p>
              <p class="mt-0.5 text-sm tabular-nums text-ink-gray-6">
                {{ __('Total value: {0}', [moneyIn(result.total_amount, result.currency)]) }}
              </p>
            </div>
            <div v-if="!csvCleared" class="flex flex-wrap items-center gap-2">
              <Button
                :variant="csvDownloaded ? 'subtle' : 'solid'"
                theme="gray"
                icon-left="lucide-download"
                :label="csvDownloaded ? __('Download again') : __('Download CSV')"
                :loading="downloading"
                :disabled="clearingCsv"
                @click="batch.downloadGeneratedCsv()"
              />
              <Button
                v-if="csvDownloaded"
                variant="solid"
                theme="gray"
                icon-left="lucide-check"
                :label="__('I saved the CSV')"
                :loading="clearingCsv"
                :disabled="downloading"
                @click="batch.confirmCsvSaved()"
              />
            </div>
            <span v-else class="inline-flex items-center gap-1.5 text-sm font-medium text-ink-green-6">
              <span class="lucide-circle-check size-4" aria-hidden="true" />
              <span>{{ __('CSV saved and cleared') }}</span>
            </span>
          </div>
        </div>

        <dl class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1 px-4 text-sm">
          <div class="flex items-center justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Cards created') }}</dt>
            <dd class="font-medium tabular-nums text-ink-gray-9">{{ count(result.created_count) }}</dd>
          </div>
          <div v-if="journalEntries.length" class="flex items-start justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">
              {{ journalEntries.length === 1 ? __('Journal Entry') : __('Journal Entries') }}
            </dt>
            <dd class="flex flex-wrap justify-end gap-x-3 gap-y-1">
              <a
                v-for="entry in journalEntries"
                :key="entry"
                :href="erpnextLink('Journal Entry', entry)"
                target="_blank"
                rel="noopener"
                class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
              >
                <span>{{ entry }}</span>
                <span class="lucide-arrow-up-right size-3.5 text-ink-gray-5" aria-hidden="true" />
              </a>
            </dd>
          </div>
        </dl>

        <div
          v-if="confirmingDiscardCsv && hasUnclearedCsv"
          class="space-y-3 rounded-5 border border-outline-amber-2 bg-surface-amber-1 p-3.5"
          role="alert"
        >
          <p class="text-sm text-ink-amber-7">
            {{ __("You haven't confirmed that you saved the CSV of codes. Starting another batch permanently clears it.") }}
          </p>
          <div class="flex flex-wrap items-center justify-end gap-2">
            <Button
              variant="subtle"
              theme="red"
              size="sm"
              :label="__('Clear CSV and start new')"
              :loading="clearingCsv"
              :disabled="downloading"
              @click="discardCsv"
            />
            <Button
              variant="solid"
              theme="gray"
              size="sm"
              icon-left="lucide-download"
              :label="csvDownloaded ? __('Download again') : __('Download CSV')"
              :loading="downloading"
              :disabled="clearingCsv"
              @click="batch.downloadGeneratedCsv()"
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
          v-if="journalEntries.length"
          class="flex items-start justify-between gap-3 rounded-5 border border-outline-gray-1 px-4 py-2.5 text-sm"
        >
          <span class="text-ink-gray-6">
            {{ journalEntries.length === 1 ? __('Opening Journal Entry') : __('Opening Journal Entries') }}
          </span>
          <div class="flex flex-wrap justify-end gap-x-3 gap-y-1">
            <a
              v-for="entry in journalEntries"
              :key="entry"
              :href="erpnextLink('Journal Entry', entry)"
              target="_blank"
              rel="noopener"
              class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
            >
              <span>{{ entry }}</span>
              <span class="lucide-arrow-up-right size-3.5 text-ink-gray-5" aria-hidden="true" />
            </a>
          </div>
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
            {{
              result.gift_cards.length > 20
                ? __('First 20 of {0} imported gift cards', [count(result.gift_cards.length)])
                : __('Imported gift cards')
            }}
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

      <form v-else id="bulk-gift-card-form" class="-mb-2 space-y-4" @submit.prevent="batch.submit()">
        <TabButtons :model-value="mode" @update:model-value="batch.setMode($event)" :options="modeOptions" fluid />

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
              :label="__('Add code prefix')"
              @click="showCodePrefix = true"
            />
            <Button
              v-if="!showExpirationDate"
              variant="subtle"
              theme="gray"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Add expiration date')"
              @click="showExpirationDate = true"
            />
            <Button
              v-if="!showInternalNote"
              variant="subtle"
              theme="gray"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Add internal note')"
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
                {{ __('Required: code (8–32 letters or numbers) and balance. Optional: currency, initial_value, customer, recipient_email, recipient_name, expires_on (YYYY-MM-DD, blank never expires), and note. Imported cards do not send emails, and invalid rows are skipped.') }}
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
                :label="__('Download sample CSV')"
                @click="batch.downloadSampleCsv()"
              />
              <Button
                v-if="importDraft.csvContent"
                variant="ghost"
                theme="red"
                size="sm"
                :label="__('Clear CSV')"
                @click="batch.clearCsvFile()"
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
                    : csvPreview.rowCount === 1
                      ? __('1 row detected')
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
          @click="batch.reconnect()"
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
          :label="mode === 'import' ? __('Import gift cards') : __('Generate gift cards')"
          :loading="isBusy"
          :disabled="isBusy"
        />
      </div>
    </template>
  </Dialog>
</template>
