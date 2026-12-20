<script setup>
/**
 * Create a sellable product in one screen, beside the store pages it will make. catalog.create_product
 * builds the template, variants and prices, and resolves every ERPNext default server-side.
 */
import { computed, nextTick, onScopeDispose, ref, toRefs, watch } from 'vue'
import { FormControl, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { toastUnlessDuplicate, trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { errorMessage } from '../data/errors'
import { addProduct, closeAddProduct } from '../data/addProduct'
import {
  findCollectionCategory,
  findTitleStoreCategory,
  getCategoryOptions,
  getTaxonomyId,
  getTaxonomyValue,
} from '../data/categorySearch'
import { storeExamples } from '../data/categoryExamples'
import { useDialogDraft } from '../data/useDialogDraft'
import { MAX_PRODUCT_OPTIONS, countVariants, emptyOptionRow, optionPayload, variantLimitError } from '../data/optionSizes'
import {
  PLACEHOLDER_ATTRIBUTE,
  hasPrice,
  newProductPageOption,
  newProductTitleLimit,
  originalPriceError,
  priceInputRates,
  titleLengthError,
} from '../data/product'
import { productRoute } from '../ia/routes'
import { __ } from '../data/translation'
import { useVariantJob } from '../data/variantJob'
import { captureEvent } from '../telemetry'
import CategoryPicker from './CategoryPicker.vue'
import FormDialog from './FormDialog.vue'
import NewProductPreview from './NewProductPreview.vue'
import OptionRows from './OptionRows.vue'
import PriceFields from './PriceFields.vue'
import VariantJobProgress from './VariantJobProgress.vue'

const router = useRouter()

const { draft, resetDraft } = useDialogDraft('add-product', () => ({
  title: '',
  price: null,
  originalPrice: null,
  category: '',
  categoryPicked: false,
  optionRows: [],
}))
const { title, price, originalPrice, category, categoryPicked, optionRows } = toRefs(draft)
const titleError = ref('')
const optionPickerOpen = ref(false)
const categoryPickerOpen = ref(false)
const pickerOpen = computed(() => optionPickerOpen.value || categoryPickerOpen.value)
const categorySelection = ref(null)

const suggestedOptions = ref([])
watch(
  [category, categorySelection],
  async ([value, selected]) => {
    suggestedOptions.value = []
    const name = selected?.value === value ? selected.name : ''
    const isCurrent = () => category.value === value && categorySelection.value === selected
    const taxonomyId = getTaxonomyId(value)
    const found = taxonomyId ? { id: taxonomyId, name } : name ? await findCollectionCategory(name) : null
    if (!found?.name || !isCurrent()) return
    const options = await getCategoryOptions(found.id)
    if (!isCurrent()) return
    suggestedOptions.value = options
  },
  { immediate: true },
)

const defaultCategoryRequest = useAdminRead('catalog.get_default_category', { immediate: false })

function pickCategory(value) {
  if ((value ?? '') !== category.value) optionRows.value = optionRows.value.filter((row) => row.values.length)
  category.value = value ?? ''
  categoryPicked.value = Boolean(value)
}

const TITLE_MATCH_DEBOUNCE_MS = 300

async function matchTitle(text) {
  if (!addProduct.open) return
  const { category: match } = text.trim() ? await findTitleStoreCategory(text) : { category: null }
  if (title.value !== text || categoryPicked.value) return
  category.value = match ? getTaxonomyValue(match.id) : (defaultCategoryRequest.data ?? '')
}

const isOptionRow = (row) =>
  typeof row?.attribute === 'string' && Array.isArray(row.values) && row.values.every((value) => typeof value === 'string')

async function loadForm() {
  titleError.value = ''
  optionRows.value = optionRows.value
    .filter(isOptionRow)
    .slice(0, MAX_PRODUCT_OPTIONS)
    .map((row) => ({ attribute: row.attribute, values: row.values, open: false, isNew: row.isNew === true }))
  if (category.value && isDirty.value) {
    matchTitle(title.value)
    return
  }
  categoryPicked.value = false
  category.value = ''
  await defaultCategoryRequest.reload()
  if (addProduct.open && !category.value) category.value = defaultCategoryRequest.data ?? ''
  matchTitle(title.value)
}

watch(
  () => addProduct.open,
  (open) => {
    if (!open) return
    captureEvent('add_product_dialog_opened')
    loadForm()
  },
)

let titleTimer = null
watch(title, (text) => {
  titleError.value = ''
  clearTimeout(titleTimer)
  titleTimer = setTimeout(() => matchTitle(text), TITLE_MATCH_DEBOUNCE_MS)
})
onScopeDispose(() => clearTimeout(titleTimer))

function discardDraft() {
  resetDraft()
  titleError.value = ''
}

const variantCount = computed(() => countVariants(optionRows.value))
const emptyOption = computed(() => emptyOptionRow(optionRows.value))
const pageOption = computed(() => newProductPageOption(optionRows.value))
const summary = computed(() => {
  if (!optionRows.value.length || emptyOption.value) return ''
  const variants = variantCount.value === 1 ? __('1 variant') : __('{0} variants', [variantCount.value])
  if (pageOption.value.attribute === PLACEHOLDER_ATTRIBUTE) return variants
  return __('{0}. Each {1} gets its own page and photos.', [variants, pageOption.value.attribute.toLowerCase()])
})

const priceError = computed(() => originalPriceError({ price: price.value, originalPrice: originalPrice.value }))

// Quiet, so a taken title is said once, on its field. Every other refusal still gets its one toast.
const createAction = useAdminAction('catalog.create_product', { quiet: true, onError: toastUnlessDuplicate })
const variantJob = useVariantJob()
const submitting = computed(() => createAction.loading || variantJob.running.value)

const hasValue = (value) => value !== null && value !== ''
const isDirty = computed(
  () =>
    Boolean(title.value.trim()) ||
    hasValue(price.value) ||
    hasValue(originalPrice.value) ||
    optionRows.value.length > 0,
)

const titleField = ref(null)

// The refusal disables the primary, which drops focus to the page; the merchant's next move is a
// new title, so focus goes back there with the old one selected to type over.
async function focusTitle() {
  await nextTick()
  const input = titleField.value?.querySelector('input')
  input?.focus()
  input?.select()
  input?.scrollIntoView({ block: 'nearest' })
}

// create_product writes no Item Price for a zero rate, so the price is required. The first thing
// still missing is named beside the button, so a disabled button is never silent.
const titleLimit = computed(() => newProductTitleLimit(pageOption.value.attribute, pageOption.value.values))
const shownTitleError = computed(() => titleError.value || titleLengthError(title.value, titleLimit.value))

const missingReason = computed(() => {
  if (!title.value.trim()) return __('Add a title to continue.')
  if (shownTitleError.value) return __('Change the title to continue.')
  if (!hasPrice(price.value) && hasPrice(originalPrice.value)) return __('Enter a discounted price to continue.')
  if (!hasPrice(price.value)) return __('Enter a price above zero to continue.')
  if (priceError.value) return __('Fix the discounted price to continue.')
  if (!category.value) return __('Pick a category to continue.')
  if (emptyOption.value) return __('Pick at least one {0} to continue.', [emptyOption.value.attribute.toLowerCase()])
  if (variantLimitError(optionRows.value)) return __('Remove some option values to continue.')
  return ''
})

async function submit() {
  if (missingReason.value || submitting.value) return
  // Read before the wait: the toast and the jump must name this product, not whatever the form
  // holds by the time the server answers.
  const productTitle = title.value.trim()

  const rates = priceInputRates({ price: price.value, originalPrice: originalPrice.value })
  const added = await trySubmit(createAction, {
    title: productTitle,
    category: category.value,
    options: optionPayload(optionRows.value),
    price: rates.default_rate,
    sale_price: rates.sale_rate,
  })
  if (!added) {
    if (createAction.error?.type === 'DuplicateEntryError') {
      titleError.value = __('A product with this title already exists.')
      focusTitle()
    }
    return
  }

  const created = createAction.data
  if (created?.queued) {
    try {
      await variantJob.track(created)
    } catch (error) {
      toast.error(errorMessage(error))
      variantJob.reset()
      return
    }
    variantJob.reset()
  }

  discardDraft()
  toast.success(__('"{0}" created', [productTitle]))
  // The dialog cannot be dismissed while this runs, but it can be closed from elsewhere (a route
  // change, the onboarding finishing); then the merchant has moved on and is not pulled back.
  if (!addProduct.open) return
  closeAddProduct()
  router.push(productRoute(created.name))
}
</script>

<template>
  <FormDialog
    v-model:open="addProduct.open"
    :title="__('Add product')"
    size="5xl"
    :primary-label="__('Add product')"
    :primary-disabled="Boolean(missingReason)"
    :loading="submitting"
    :reason="missingReason"
    :note="__('Draft saved on this device.')"
    :dismissible="!pickerOpen"
    :dirty="isDirty"
    keeps-draft
    @submit="submit"
    @discard="discardDraft"
  >
    <div class="md:grid md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] md:items-start md:gap-6">
      <div class="min-w-0 space-y-5">
        <p class="text-p-sm text-ink-gray-6">{{ __('Start with a draft. Add photos and stock on the next screen.') }}</p>
        <div ref="titleField">
          <FormControl
            v-model="title"
            :label="__('Title')"
            :placeholder="storeExamples.productTitle"
            :error="shownTitleError"
            required
          />
        </div>

        <PriceFields
          v-model:price="price"
          v-model:original-price="originalPrice"
          :original-price-error="priceError"
        />

        <CategoryPicker
          v-model:open="categoryPickerOpen"
          v-model:selection="categorySelection"
          :model-value="category"
          :label="__('Category')"
          required
          @update:model-value="pickCategory"
        />

        <section class="space-y-3 rounded-4 border border-outline-gray-1 p-4">
          <h3 class="text-base-semibold text-ink-gray-8">{{ __('Options') }}</h3>
          <OptionRows
            v-model="optionRows"
            v-model:picker-open="optionPickerOpen"
            reorderable
            :summary="summary"
            :suggested-options="suggestedOptions"
          />
          <VariantJobProgress v-if="variantJob.progress.value" :progress="variantJob.progress.value" />
        </section>
      </div>

      <!-- Below md the dialog is too narrow for a page beside the form; Group by alone carries it there. -->
      <NewProductPreview
        class="hidden md:sticky md:top-0 md:block"
        :title="title"
        v-model:price="price"
        v-model:original-price="originalPrice"
        :collection="categorySelection?.name ?? ''"
        :option-rows="optionRows"
      />
    </div>
  </FormDialog>
</template>
