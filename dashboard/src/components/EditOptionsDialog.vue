<script setup>
import { computed, ref, watch } from 'vue'
import { Alert, toast } from 'frappe-ui'
import { useAdminAction, trySubmit } from '../data/api'
import { getCategoryOptions } from '../data/categorySearch'
import { emptyOptionRow, optionPayload, optionRowChanges, pickedColors, variantLimitError } from '../data/optionSizes'
import { PLACEHOLDER_ATTRIBUTE, TITLE_MAX_LENGTH } from '../data/product'
import { __ } from '../data/translation'
import { startVariantJob } from '../data/variantJob'
import FormDialog from './FormDialog.vue'
import OptionRows from './OptionRows.vue'

const props = defineProps({ product: { type: Object, required: true } })
const emit = defineEmits(['saved'])
const open = defineModel('open', { type: Boolean, default: false })

const rows = ref([])
const pickerOpen = ref(false)

const current = computed(() => props.product.options ?? [])
const hasOptions = computed(() => current.value.length > 0)
const hasPages = computed(() => props.product.option_attribute !== PLACEHOLDER_ATTRIBUTE)

watch(open, (isOpen) => {
  if (!isOpen) return
  rows.value = current.value.map((option) => ({ attribute: option.attribute, values: [...option.values], open: false }))
})

const suggestedOptions = ref([])
watch(
  [open, () => props.product.product_type],
  async ([isOpen, productType]) => {
    if (!isOpen) return
    const options = productType ? await getCategoryOptions(productType) : []
    if (open.value && productType === props.product.product_type) suggestedOptions.value = options
  },
  { immediate: true },
)

const live = computed(() => props.product.variants.flatMap((variant) => variant.sizes.map((size) => size.values ?? [])))
const changes = computed(() => optionRowChanges({ current: current.value, live: live.value, rows: rows.value }))
const hasPickedColors = computed(() => rows.value.some((row) => Object.keys(pickedColors(row)).length))
const isUnchanged = computed(
  () => !changes.value.replaces && !changes.value.added && !changes.value.removed && !hasPickedColors.value,
)

// Whole sentences, like every other line in the dialog, so each half ends with its own period.
const summary = computed(() => {
  if (!rows.value.length || emptyOptionRow(rows.value)) return ''
  const { added, removed } = changes.value
  const parts = []
  if (added === 1) parts.push(__('1 variant will be added.'))
  else if (added) parts.push(__('{0} variants will be added.', [added]))
  if (removed === 1) parts.push(__('1 variant will be disabled.'))
  else if (removed) parts.push(__('{0} variants will be disabled.', [removed]))
  return parts.join(' ')
})

const nameError = computed(() => {
  const [first] = rows.value
  if (!first || (!hasPages.value && first.attribute === current.value[0]?.attribute)) return ''
  const room = TITLE_MAX_LENGTH - props.product.id.length
  if (!hasPages.value && ` ${first.attribute}`.length > room) {
    return __("This product's name is too long to switch to {0}.", [first.attribute])
  }
  const tooLong = first.values.find((value) => ` - ${value}`.length > room)
  return tooLong ? __('“{0}” is too long for this product. Use {1} characters or fewer.', [tooLong, room - 3]) : ''
})

const blockedReason = computed(() => {
  if (!rows.value.length) return __('Add at least one option to continue.')
  const empty = emptyOptionRow(rows.value)
  if (empty) return __('Pick at least one {0} to continue.', [empty.attribute.toLowerCase()])
  if (variantLimitError(rows.value)) return __('Remove some option values to continue.')
  if (isUnchanged.value) return __('Nothing has changed yet.')
  return nameError.value
})

const tracksStock = computed(() => props.product.tracks_stock !== false)

// What saving does, in one quiet paragraph under the summary rather than a stack of alerts.
const consequenceHint = computed(() => {
  if (changes.value.replaces) return ''
  const firstName = (rows.value[0]?.attribute ?? '').toLowerCase()
  return [
    changes.value.removed &&
      (tracksStock.value
        ? __('Variants you remove leave the store but are not deleted: past orders keep them, and adding the value again brings it back with its stock and price.')
        : __('Variants you remove leave the store but are not deleted: past orders keep them, and adding the value again brings it back with its price.')),
    changes.value.added &&
      __('A new variant takes the price of its {0}. A new {0} takes the product price and starts as not published.', [firstName]),
  ]
    .filter(Boolean)
    .join(' ')
})

const currentStock = computed(() =>
  tracksStock.value
    ? props.product.variants.reduce((total, variant) => total + variant.sizes.reduce((sum, size) => sum + (size.stock ?? 0), 0), 0)
    : 0,
)
const replaceHint = computed(() => {
  if (!tracksStock.value) {
    return hasOptions.value
      ? __(
          'The current variants go off sale and keep their past orders. New variants start unpublished with no photos — add photos and publish them after saving.',
        )
      : __(
          'The current item goes off sale and keeps its past orders. New variants start unpublished with no photos — add photos and publish them after saving.',
        )
  }
  if (!hasOptions.value) {
    return currentStock.value
      ? __(
          'The current item goes off sale and keeps its {0} in stock and its past orders. New variants start unpublished with no stock or photos — add photos, restock, and publish them after saving.',
          [currentStock.value],
        )
      : __(
          'The current item goes off sale and keeps its past orders. New variants start unpublished with no stock or photos — add photos, restock, and publish them after saving.',
        )
  }
  return currentStock.value
    ? __(
        'The current variants go off sale and keep their {0} in stock and their past orders. New variants start unpublished with no stock or photos — add photos, restock, and publish them after saving.',
        [currentStock.value],
      )
    : __(
        'The current variants go off sale and keep their past orders. New variants start unpublished with no stock or photos — add photos, restock, and publish them after saving.',
      )
})

const saveAction = useAdminAction('catalog.save_product_options')

async function save() {
  if (blockedReason.value || saveAction.loading) return

  const saved = await trySubmit(saveAction, {
    item_template: props.product.id,
    options: optionPayload(rows.value),
  })
  if (!saved) return

  const result = saveAction.data
  if (result?.queued) {
    startVariantJob(result, { title: props.product.title })
    open.value = false
    emit('saved')
    return
  }

  const { created, disabled, restored } = result
  const parts = [
    created && __('{0} added', [created]),
    restored && __('{0} restored', [restored]),
    disabled && __('{0} disabled', [disabled]),
  ].filter(Boolean)
  toast.success(parts.length ? __('Variants updated: {0}', [parts.join(', ')]) : __('Product updated'))
  open.value = false
  emit('saved')
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    :title="hasOptions ? __('Edit options') : __('Add options')"
    :primary-label="changes.replaces ? __('Replace variants') : __('Save options')"
    :primary-disabled="Boolean(blockedReason)"
    :reason="blockedReason"
    :loading="saveAction.loading"
    :dismissible="!pickerOpen"
    :dirty="!isUnchanged"
    @submit="save"
  >
    <div class="space-y-5">
      <Alert
        v-if="changes.replaces && rows.length"
        theme="amber"
        :title="hasOptions ? __('Changing the options replaces the current variants') : __('Adding options replaces the current item')"
        :description="replaceHint"
      />

      <OptionRows
        v-model="rows"
        v-model:picker-open="pickerOpen"
        :locked-first="hasPages && hasOptions"
        :summary="summary"
        :suggested-options="suggestedOptions"
      />

      <p v-if="summary && consequenceHint" class="text-p-sm text-ink-gray-6">{{ consequenceHint }}</p>
    </div>
  </FormDialog>
</template>
