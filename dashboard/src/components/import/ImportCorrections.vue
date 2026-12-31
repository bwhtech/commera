<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Button, Select, TextInput } from 'frappe-ui'
import { useAdminRead } from '../../data/api'
import { goToStep, imp, importBusy, repairImport } from '../../data/importFlow'
import { __ } from '../../data/translation'
import NewCollectionDialog from '../NewCollectionDialog.vue'

const rejected = computed(() => imp.rows.filter((row) => row.issue?.level === 'error'))
const missing = computed(() => [...new Set(rejected.value.filter((row) => row.missing_collection).map((row) => row.collection))])
const invalidPrices = computed(() => rejected.value.filter((row) => row.sale_price <= 0))
const collections = useAdminRead('catalog.get_categories')
const choices = computed(() => [
  { label: __('Choose a replacement'), value: '' },
  ...(collections.data ?? []).map((name) => ({ label: name, value: name })),
])
const replacements = ref(new Map())
const prices = ref({})
const adding = ref(false)
const source = ref('')
const missingCategory = __('Missing category')

function missingCollectionLabel(name) {
  const count = imp.rows.filter((row) => row.collection === name).length
  const label = name || missingCategory
  return count === 1 ? __('Replace {0} · 1 row', [label]) : __('Replace {0} · {1} rows', [label, count])
}
const dirty = computed(() => [...replacements.value.values(), ...Object.values(prices.value)].some(Boolean))
watch(dirty, (value) => (imp.pendingCorrections = value), { flush: 'sync' })
onBeforeUnmount(() => (imp.pendingCorrections = false))

async function created(name) {
  await collections.reload()
  replacements.value.set(source.value, name)
}

function clearEdits() {
  prices.value = {}
  replacements.value.clear()
}

async function apply() {
  const cells = { ...imp.repairs.cells }
  for (const row of imp.rows) {
    const patch = { ...cells[row.row] }
    if (replacements.value.get(row.collection)) patch.collection = replacements.value.get(row.collection)
    if (prices.value[row.row]) patch.sale_price = prices.value[row.row]
    if (Object.keys(patch).length) cells[row.row] = patch
  }
  if (await repairImport({ ...imp.repairs, cells })) clearEdits()
}

function download() {
  const rows = [imp.headers, ...rejected.value.map((row) => row.source_cells)]
  const quote = (cell) => {
    const text = String(cell ?? '')
    const safe = /^\s*[=+@-]/.test(text) ? "'" + text : text
    return '"' + safe.replaceAll('"', '""') + '"'
  }
  const csv = rows.map((row) => row.map(quote).join(',')).join('\r\n')
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }))
  link.download = 'skipped-products.csv'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
</script>

<template>
  <div v-if="rejected.length" class="space-y-3 rounded-5 border border-outline-gray-2 p-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h3 class="text-base font-medium text-ink-gray-9">{{ __('Fix skipped rows') }}</h3>
      <Button icon-left="lucide-download" :label="__('Download skipped rows')" @click="download" />
    </div>
    <div v-for="name in missing" :key="name" class="grid items-center gap-2 sm:grid-cols-2">
      <span class="text-sm text-ink-gray-7">
        {{ missingCollectionLabel(name) }}
      </span>
      <div class="flex gap-2">
        <Select class="min-w-0 flex-1" :aria-label="__('Replacement category')" :options="choices" :model-value="replacements.get(name) || ''" :disabled="importBusy" @update:model-value="replacements.set(name, $event)" />
        <Button :label="__('New')" :disabled="importBusy" @click="source = name; adding = true" />
      </div>
    </div>
    <div v-for="row in invalidPrices" :key="row.row" class="grid items-center gap-2 sm:grid-cols-2">
      <span class="text-sm text-ink-gray-7">{{ __('Row {0} · {1}', [row.row, row.title]) }}</span>
      <TextInput v-model="prices[row.row]" type="number" :aria-label="__('Price for row {0}', [row.row])" :placeholder="__('Enter price')" :disabled="importBusy" />
    </div>
    <div v-if="missing.length || invalidPrices.length" class="flex justify-end gap-2">
      <Button v-if="dirty" :label="__('Revert')" :disabled="importBusy" @click="clearEdits" />
      <Button variant="solid" :label="__('Check corrections')" :disabled="!dirty" :loading="importBusy" @click="apply" />
    </div>
    <NewCollectionDialog v-model:open="adding" @created="created" />
  </div>
  <div v-if="imp.checkError" class="text-sm text-ink-red-4" role="alert">{{ imp.checkError }}</div>
  <div v-else-if="Object.keys(imp.repairs.cells).length && !dirty" class="flex flex-wrap items-center gap-2 text-sm text-ink-gray-7">
    <span role="status">{{ __('Corrections checked. The original file is unchanged.') }}</span>
    <Button v-if="imp.counts.ready" :label="__('Review photos')" @click="goToStep('images')" />
    <Button :label="__('Undo corrections')" :disabled="importBusy" @click="repairImport({ ...imp.repairs, cells: {} })" />
  </div>
</template>
