<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { Button, Dialog, FormControl, FrappeResponseError, toast, useFileUpload } from 'frappe-ui'
import { trySubmit, useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage, uploadErrorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

const props = defineProps({
  // Target languages: { code, name }.
  languages: { type: Array, required: true },
})
const emit = defineEmits(['imported'])
const open = defineModel('open', { type: Boolean, default: false })

const language = ref('')
const importAction = useAdminAction('translations.import_translations')
// A large file imports in a background job. No socket is open in the dashboard, so this polls it.
const POLL_DELAY = 2000
// A poll that does not reach the server is retried, slower each time: the job keeps running meanwhile.
const MAX_POLL_DELAY = 30000
const jobId = ref('')
const statusRequest = useAdminRead('translations.get_import_status', {
  immediate: false,
  quiet: true,
  params: () => ({ job_id: jobId.value }),
})
let pollTimer = null
const { upload } = useFileUpload()
const fileInput = ref(null)
const isImporting = ref(false)
const report = ref(null)

watch(() => props.languages, (available) => {
  if (!available.some(({ code }) => code === language.value)) {
    language.value = available[0]?.code ?? ''
  }
}, { immediate: true })

watch(open, (isOpen) => {
  if (!isOpen) return
  report.value = null
  jobId.value = ''
  language.value = props.languages[0]?.code ?? ''
})

async function importFile(event) {
  const file = event.target.files?.[0]
  // Cleared so that picking the same file again, after fixing it, fires `change` again.
  event.target.value = ''
  if (!file || !language.value || isImporting.value) return
  const targetLanguage = language.value
  report.value = null
  jobId.value = ''
  isImporting.value = true
  try {
    // Private: a merchant's working file, not a storefront asset.
    const uploaded = await upload(file, { private: true })
    const imported = await trySubmit(importAction, { file_url: uploaded.file_url, language: targetLanguage })
    if (!imported) {
      isImporting.value = false
    } else if (importAction.data?.queued) {
      jobId.value = importAction.data.job_id
      schedulePoll()
    } else {
      finish(importAction.data)
    }
  } catch (error) {
    const description = uploadErrorMessage(error)
    if (description) toast.error(__('Could not upload {0}', [file.name]), { description })
    isImporting.value = false
  }
}

function schedulePoll(delay = POLL_DELAY) {
  pollTimer = setTimeout(async () => {
    const status = await statusRequest.fetch()
    // Unmounted while the poll was in flight.
    if (!pollTimer) return
    const refusal = statusRequest.error instanceof FrappeResponseError ? statusRequest.error : null
    if (status?.status === 'done') {
      finish(status.report)
    } else if (status?.status === 'queued') {
      schedulePoll()
    } else if (status?.status === 'failed' || refusal) {
      toast.error(status?.error || errorMessage(refusal))
      isImporting.value = false
    } else {
      schedulePoll(Math.min(delay * 2, MAX_POLL_DELAY))
    }
  }, delay)
}

function finish(importReport) {
  report.value = importReport
  isImporting.value = false
  emit('imported')
}

onBeforeUnmount(() => {
  clearTimeout(pollTimer)
  pollTimer = null
})
</script>

<template>
  <Dialog
    v-model:open="open"
    :title="languages.length === 1 ? __('Import {0} translations', [languages[0].name]) : __('Import translations CSV')"
    size="md"
    :dismissible="!isImporting"
  >
    <template #default>
      <div class="space-y-4">
        <FormControl
          v-if="languages.length > 1"
          v-model="language"
          type="select"
          :label="__('Language')"
          :disabled="isImporting"
          :options="languages.map(({ code, name }) => ({ label: name, value: code }))"
        />
        <p class="text-p-sm text-ink-gray-6">
          {{
            __(
              'Upload a UTF-8 CSV exported from Commera (up to 10 MB and 10,000 rows). Non-empty translations overwrite existing ones for the selected language; blank rows are skipped. Import starts as soon as you choose a file.',
            )
          }}
        </p>
        <input ref="fileInput" type="file" accept=".csv" class="hidden" @change="importFile" />
        <Button
          :label="__('Choose CSV and import')"
          icon-left="lucide-upload"
          :loading="isImporting"
          :disabled="!language || isImporting"
          @click="fileInput.click()"
        />

        <p v-if="isImporting && jobId" class="text-p-sm text-ink-gray-6">
          {{ __('This is a large file. It is imported in the background, so this can take a few minutes.') }}
        </p>

        <section v-if="report" class="rounded-5 border border-outline-gray-1 p-4">
          <p class="text-base text-ink-gray-8">
            {{
              __('{0} updated, {1} unchanged, {2} skipped, {3} failed', [
                report.updated,
                report.unchanged,
                report.skipped,
                report.errors.length,
              ])
            }}
          </p>
          <ul v-if="report.errors.length" class="mt-3 max-h-64 divide-y divide-outline-gray-1 overflow-y-auto">
            <li v-for="error in report.errors" :key="error.row" class="flex gap-3 py-2 text-p-sm">
              <span class="shrink-0 tabular-nums text-ink-gray-5">{{ __('Row {0}', [error.row]) }}</span>
              <!-- min-w-0 lets a long identification wrap instead of widening the dialog. -->
              <span class="min-w-0 break-words text-ink-red-6">{{ error.message }}</span>
            </li>
          </ul>
        </section>
      </div>
    </template>
  </Dialog>
</template>
