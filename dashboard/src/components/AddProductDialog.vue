<script setup>
/**
 * Create a sellable product in one screen: catalog.create_product does the rest
 * (Item template + variants, Style Attribute Configurator, generate_variants, prices).
 * Company, warehouse, price list, UOM and naming series are resolved server-side —
 * this dialog never shows an ERPNext concept the owner did not ask for.
 */
import { computed, nextTick, ref, toRefs, watch } from 'vue'
import { Button, Combobox, FormControl, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { toastUnlessDuplicate, trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { addProduct, closeAddProduct } from '../data/addProduct'
import { storeExamples } from '../data/categoryExamples'
import { useDialogDraft } from '../data/useDialogDraft'
import { useLinkSearch } from '../data/linkSearch'
import { MAX_PRODUCT_OPTIONS, countVariants, emptyOptionRow, variantLimitError } from '../data/optionSizes'
import {
  PLACEHOLDER_ATTRIBUTE,
  hasPrice,
  newProductPageOption,
  newProductTitleLimit,
  originalPriceError,
  priceInputRates,
  sameName,
  titleLengthError,
} from '../data/product'
import { productRoute } from '../ia/routes'
import { __ } from '../data/translation'
import FormDialog from './FormDialog.vue'
import OptionRows from './OptionRows.vue'
import PriceFields from './PriceFields.vue'

const router = useRouter()

const { draft, resetDraft } = useDialogDraft('add-product', () => ({
  title: '',
  price: null,
  originalPrice: null,
  collection: '',
  showOptions: false,
  optionRows: [],
}))
const { title, price, originalPrice, collection, showOptions, optionRows } = toRefs(draft)
const titleError = ref('')
const optionPickerOpen = ref(false)

const collectionSearch = useLinkSearch('catalog.get_collections', () => ({}), () => collection.value)
const pickerOpen = computed(() => optionPickerOpen.value || collectionSearch.open.value)

const defaultCollectionRequest = useAdminRead('catalog.get_default_collection')

const collectionOptions = computed(() => {
  const names = collectionSearch.results.data ?? []
  const listed = collection.value && !names.includes(collection.value) ? [collection.value, ...names] : names
  return [
    ...listed.map((name) => ({ label: name, value: name })),
    {
      type: 'custom',
      key: 'create-collection',
      label: __('Create collection'),
      slot: 'create',
      icon: 'lucide-plus',
      condition: ({ query }) => Boolean(query.trim()) && !listed.some((name) => sameName(name, query)),
      onClick: ({ query }) => createCollection(query.trim()),
    },
  ]
})

const lookedUpCollection = ref('')
const collectionLookup = useAdminRead('catalog.get_collections', {
  immediate: false,
  params: () => ({ search_text: lookedUpCollection.value }),
})

async function findCollection(name) {
  lookedUpCollection.value = name
  await collectionLookup.reload()
  return (collectionLookup.data ?? []).find((existing) => sameName(existing, name)) ?? ''
}

const createCollectionAction = useAdminAction('catalog.create_collection', { quiet: true, onError: toastUnlessDuplicate })

async function createCollection(name) {
  if (createCollectionAction.loading) return
  if (await trySubmit(createCollectionAction, { title: name })) {
    collection.value = createCollectionAction.data.name
  } else if (createCollectionAction.error?.type === 'DuplicateEntryError') {
    collection.value = (await findCollection(name)) || collection.value
  }
}

const isOptionRow = (row) =>
  typeof row?.attribute === 'string' && Array.isArray(row.values) && row.values.every((value) => typeof value === 'string')

async function loadForm() {
  titleError.value = ''
  optionRows.value = optionRows.value
    .filter(isOptionRow)
    .slice(0, MAX_PRODUCT_OPTIONS)
    .map((row) => ({ attribute: row.attribute, values: row.values, open: false }))
  const restored = collection.value
  if (restored && isDirty.value && (await findCollection(restored)) === restored) return
  if (!addProduct.open || collection.value !== restored) return
  collection.value = ''
  await defaultCollectionRequest.reload()
  if (addProduct.open && !collection.value) collection.value = defaultCollectionRequest.data ?? ''
}

watch(
  () => addProduct.open,
  (open) => {
    if (open) loadForm()
  },
)

watch(title, () => (titleError.value = ''))

function clearOptions() {
  showOptions.value = false
  optionRows.value = []
}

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

// Anything closing would throw away. The collection is not counted: it is preselected, not typed.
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

// The price is required. create_product only writes Item Prices for a rate above zero, so a product
// created without one carries no Item Price row at all and reads as 0 until someone prices it by hand.
// The first thing still missing is named next to the button, so a disabled button is never silent.
const titleLimit = computed(() => newProductTitleLimit(pageOption.value.attribute, pageOption.value.values))
const shownTitleError = computed(() => titleError.value || titleLengthError(title.value, titleLimit.value))

const missingReason = computed(() => {
  if (!title.value.trim()) return __('Add a title to continue.')
  if (shownTitleError.value) return __('Change the title to continue.')
  if (!hasPrice(price.value)) return __('Enter a price above zero to continue.')
  if (priceError.value) return __('Fix the original price to continue.')
  if (!collection.value) return __('Pick a collection to continue.')
  if (emptyOption.value) return __('Pick at least one {0} to continue.', [emptyOption.value.attribute.toLowerCase()])
  if (variantLimitError(optionRows.value)) return __('Remove some option values to continue.')
  return ''
})

async function submit() {
  if (missingReason.value || createAction.loading) return
  // Read before the wait: the toast and the jump must name this product, not whatever the form
  // holds by the time the server answers.
  const productTitle = title.value.trim()

  const rates = priceInputRates({ price: price.value, originalPrice: originalPrice.value })
  const added = await trySubmit(createAction, {
    title: productTitle,
    collection: collection.value,
    options: optionRows.value.map((row) => ({ attribute: row.attribute, values: row.values })),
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
    :primary-label="__('Add product')"
    :primary-disabled="Boolean(missingReason)"
    :loading="createAction.loading"
    :reason="missingReason"
    :note="__('Saved, but not published yet. You add photos next.')"
    :dismissible="!pickerOpen"
    :dirty="isDirty"
    keeps-draft
    @submit="submit"
    @discard="discardDraft"
  >
    <div class="space-y-5">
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

      <Combobox
        v-model:open="collectionSearch.open.value"
        v-model:query="collectionSearch.query.value"
        :model-value="collection"
        :label="__('Collection')"
        :description="__('Collections group products in your store, like {0} or {1}.', storeExamples.collections)"
        :placeholder="__('Pick or create a collection')"
        :options="collectionOptions"
        :filterable="false"
        :loading="collectionSearch.results.loading && !collectionSearch.results.data"
        :empty-text="__('No collections yet. Type a name to create one.')"
        required
        @update:model-value="(value) => (collection = value ?? '')"
      >
        <template #item-create="{ query }">{{ __('Create collection “{0}”', [query.trim()]) }}</template>
      </Combobox>

      <Button
        v-if="!showOptions"
        class="-ms-2"
        variant="ghost"
        icon-left="lucide-plus"
        :label="__('Add options like size or color')"
        @click="showOptions = true"
      />

      <section v-else class="space-y-4 rounded-4 border border-outline-gray-1 p-4">
        <div class="flex items-start gap-3">
          <h3 class="min-w-0 flex-1 text-base-semibold text-ink-gray-8">{{ __('Options') }}</h3>
          <Button variant="ghost" :label="__('Remove')" @click="clearOptions" />
        </div>

        <OptionRows v-model="optionRows" v-model:picker-open="optionPickerOpen" :summary="summary" />
      </section>
    </div>
  </FormDialog>
</template>
