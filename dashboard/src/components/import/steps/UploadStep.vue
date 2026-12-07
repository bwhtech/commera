<script setup>
import { computed, nextTick, ref } from 'vue'
import { Button, ScrollArea, Spinner, useFileUpload } from 'frappe-ui'
import { trySubmit } from '../../../data/api'
import { errorMessage } from '../../../data/errors'
import {
  applyValidation,
  beginPhase,
  clearImportFile,
  endPhase,
  fillDefaultCollection,
  imp,
  isCurrentImport,
  validateImportAction,
} from '../../../data/importFlow'
import { fileSize } from '../../../data/importMapping'
import { __ } from '../../../data/translation'
import { useIsMobile } from '../../../utils/useIsMobile'

const { upload } = useFileUpload()

// A phone has no drag: its drop zone names the button a thumb taps instead.
const isMobile = useIsMobile()

// "The first 3 of 3 rows" reads like part of the file is hidden, so a short file says it is all there.
const previewLine = computed(() => {
  const total = imp.counts.total
  if (imp.preview.length < total) return __('The first {0} of {1} rows, as they are in your file.', [imp.preview.length, total])
  if (total === 1) return __('Your 1 row, as it is in your file.')
  return __('All {0} rows, as they are in your file.', [total])
})

// Picking a file swaps the drop zone (and its Browse files) for the file card, and removing it swaps
// them back, so the button that had focus leaves each time and focus would fall to the dialog. It
// goes to the swapped-in button instead: Remove file once the file is read (a spinner holds its place
// while it is), Browse files after a remove. Both are frappe-ui Buttons, whose root is the <button>.
const browseButton = ref(null)
const removeButton = ref(null)

async function focusButton(button) {
  await nextTick()
  button.value?.$el?.focus()
}

function removeFile() {
  clearImportFile()
  focusButton(browseButton)
}

const TEMPLATE_URL = '/api/method/commera.api.admin.imports.download_product_template'

async function pick(event) {
  const file = event?.target?.files?.[0] ?? event?.dataTransfer?.files?.[0]
  if (event?.target) event.target.value = ''
  if (!file) return
  const ticket = beginPhase('parsing')
  if (ticket === null) return

  imp.parsed = false
  imp.fileError = ''
  imp.file = { name: file.name, size: fileSize(file.size) }

  try {
    // Private: a merchant's spreadsheet is working data, not a storefront asset.
    const uploaded = await upload(file, { private: true })
    // Closed and reopened while this was uploading: the fresh flow is not reading this file.
    if (!isCurrentImport(ticket)) return
    imp.fileUrl = uploaded.file_url

    // Only an unreadable file is refused here. Columns that match nothing are the Map step's job.
    const checked = await trySubmit(validateImportAction, { file_url: imp.fileUrl })
    if (!isCurrentImport(ticket)) return
    if (!checked) {
      imp.fileError = errorMessage(validateImportAction.error)
      return
    }
    applyValidation(validateImportAction.data)
    imp.parsed = true
  } catch {
    if (!isCurrentImport(ticket)) return
    imp.fileError = __('{0} did not upload. Check your connection, then try again.', [file.name])
  } finally {
    if (endPhase(ticket)) focusButton(removeButton)
  }
  if (imp.parsed) fillDefaultCollection()
}
</script>

<template>
  <div class="space-y-6">
    <div>
      <h2 class="text-lg-semibold text-ink-gray-9">{{ __('Upload your product file') }}</h2>
      <p class="mt-1.5 text-p-base text-ink-gray-6">
        {{ __('A CSV or Excel file with one row per product, or per color and size of it. Only a title and a price are needed, and the columns can have any names.') }}
      </p>
    </div>

    <div
      v-if="!imp.file"
      class="flex flex-col items-center justify-center rounded-5 border-2 border-dashed border-outline-gray-2 bg-surface-gray-1 px-6 py-12 text-center"
      @dragover.prevent
      @drop.prevent="pick"
    >
      <div class="flex size-11 items-center justify-center rounded-full bg-surface-base text-ink-gray-6 shadow-sm">
        <span class="lucide-upload size-5" aria-hidden="true" />
      </div>
      <p class="mt-3 text-base text-ink-gray-7">{{ isMobile ? __('Choose your spreadsheet') : __('Drop your spreadsheet here') }}</p>
      <p class="mt-1 text-sm text-ink-gray-6">{{ __('.csv or .xlsx') }}</p>
      <input ref="fileInput" type="file" accept=".csv,.xlsx" class="hidden" @change="pick" />
      <Button ref="browseButton" class="mt-3" variant="solid" theme="gray" :label="__('Browse files')" @click="$refs.fileInput.click()" />
    </div>

    <div v-else class="rounded-5 border border-outline-gray-1 p-4">
      <div class="flex items-center gap-3">
        <div class="flex size-9 shrink-0 items-center justify-center rounded-4 bg-surface-gray-2 text-ink-gray-7">
          <span class="lucide-file-spreadsheet size-4" aria-hidden="true" />
        </div>
        <div class="min-w-0 flex-1">
          <div class="truncate text-base-semibold text-ink-gray-8">{{ imp.file.name }}</div>
          <div class="mt-0.5 text-sm tabular-nums text-ink-gray-6">
            {{ imp.file.size }}
            <template v-if="imp.parsed">
              · {{ imp.counts.total === 1 ? __('1 row') : __('{0} rows', [imp.counts.total]) }}
              · {{ imp.headers.length === 1 ? __('1 column') : __('{0} columns', [imp.headers.length]) }}
            </template>
          </div>
        </div>
        <Spinner v-if="imp.phase === 'parsing'" class="size-4" />
        <Button v-else ref="removeButton" variant="ghost" icon="lucide-x" :label="__('Remove file')" @click="removeFile" />
      </div>

      <p v-if="imp.phase === 'parsing'" class="mt-3 text-sm text-ink-gray-6">{{ __('Reading your file…') }}</p>
      <!-- The server's refusal is already a whole instruction ("Save it again from Excel…"), and the
           Remove file button sits right above it, so nothing is appended. -->
      <p v-else-if="imp.fileError" class="mt-3 text-p-sm text-ink-red-7" role="alert">{{ imp.fileError }}</p>

      <template v-if="imp.parsed">
        <ScrollArea orientation="horizontal" class="mt-4 rounded-4 border border-outline-gray-1">
          <table class="w-full border-collapse">
            <thead class="bg-surface-gray-1">
              <tr>
                <th
                  v-for="header in imp.headers"
                  :key="header"
                  class="whitespace-nowrap px-3 py-2 text-start text-sm font-normal text-ink-gray-6"
                >
                  {{ header }}
                </th>
              </tr>
            </thead>
            <tbody class="divide-y divide-outline-gray-1">
              <tr v-for="(row, rowIndex) in imp.preview" :key="rowIndex">
                <td
                  v-for="(value, columnIndex) in row"
                  :key="columnIndex"
                  class="max-w-48 truncate whitespace-nowrap px-3 py-2 text-sm tabular-nums text-ink-gray-7"
                >
                  {{ value }}
                </td>
              </tr>
            </tbody>
          </table>
        </ScrollArea>
        <p class="mt-2 text-sm tabular-nums text-ink-gray-6">
          {{ previewLine }}
        </p>
      </template>
    </div>

    <div v-if="!imp.file" class="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span class="text-p-sm text-ink-gray-6">{{ __('Starting from scratch?') }}</span>
      <Button variant="subtle" icon-left="lucide-download" :label="__('Download our template')" :href="TEMPLATE_URL" />
    </div>
  </div>
</template>
