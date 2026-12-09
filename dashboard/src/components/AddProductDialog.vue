<script setup>
/**
 * Create a sellable product in one screen, beside the store pages it will make. catalog.create_product
 * builds the template, variants and prices, and resolves every ERPNext default server-side.
 */
import { computed, nextTick, onScopeDispose, ref, toRefs, watch } from 'vue'
import { Combobox, FormControl, toast } from 'frappe-ui'
import TagMultiSelect from './TagMultiSelect.vue'
import { useCollections } from '../data/collections'
import { useRouter } from 'vue-router'
import { toastUnlessDuplicate, trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { addProduct, closeAddProduct } from '../data/addProduct'
import {
  findCollectionCategory,
  findTitleStoreCategory,
  getCategoryOptions,
  useCategorySearch,
} from '../data/categorySearch'
import { findTitleCollection, getCollectionPosition, getShelfName } from '../data/categoryIndex'
import { storeExamples } from '../data/categoryExamples'
import { useDialogDraft } from '../data/useDialogDraft'
import { useLinkSearch } from '../data/linkSearch'
import { MAX_PRODUCT_OPTIONS, countVariants, emptyOptionRow, optionPayload, variantLimitError } from '../data/optionSizes'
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
import { captureEvent } from '../telemetry'
import FormDialog from './FormDialog.vue'
import NewProductPreview from './NewProductPreview.vue'
import OptionRows from './OptionRows.vue'
import PriceFields from './PriceFields.vue'

const router = useRouter()

const { draft, resetDraft } = useDialogDraft('add-product', () => ({
  title: '',
  price: null,
  originalPrice: null,
  collection: '',
  collectionPicked: false,
  newCollection: '',
  collections: [],
  optionRows: [],
}))
const { title, price, originalPrice, collection, collectionPicked, newCollection, collections, optionRows } =
  toRefs(draft)
const { collectionOptions: storeCollectionOptions, load: loadCollections } = useCollections()
const titleError = ref('')
const optionPickerOpen = ref(false)

const collectionSearch = useLinkSearch('catalog.get_categories', () => ({}), () => collection.value)
const pickerOpen = computed(() => optionPickerOpen.value || collectionSearch.open.value)

const collectionQuery = computed(() =>
  collectionSearch.open.value && collectionSearch.query.value !== collection.value ? collectionSearch.query.value : '',
)
const categorySearch = useCategorySearch(collectionQuery, collectionSearch.open)
const storeCollections = useAdminRead('catalog.get_categories')

const titleCategory = ref(null)
const titleChoices = ref([])
const TITLE_SUGGESTION_LIMIT = 5

const suggestedCategories = computed(() => {
  const known = [...(storeCollections.data ?? []), ...(collectionSearch.results.data ?? [])]
  const rows = collectionQuery.value.trim()
    ? categorySearch.results.value
    : [titleCategory.value, ...titleChoices.value].filter(Boolean)
  const shelves = new Set()
  for (const row of rows) {
    const shelf = getShelfName(row)
    if (!known.some((name) => sameName(name, shelf))) shelves.add(shelf)
  }
  return collectionQuery.value.trim() ? [...shelves] : [...shelves].slice(0, TITLE_SUGGESTION_LIMIT)
})

const suggestedOptions = ref([])
const suggestedFor = ref('')
watch(
  [collection, titleCategory, collectionPicked],
  async ([name, titleMatch, picked]) => {
    suggestedOptions.value = []
    suggestedFor.value = ''
    const fromTitle = picked ? null : titleMatch
    const isCurrent = () =>
      collection.value === name && titleCategory.value === titleMatch && collectionPicked.value === picked
    const category = fromTitle ?? (name ? await findCollectionCategory(name) : null)
    if (!category || !isCurrent()) return
    const options = await getCategoryOptions(category.id)
    if (!isCurrent()) return
    suggestedOptions.value = options
    suggestedFor.value = category.name
  },
  { immediate: true },
)

const defaultCollectionRequest = useAdminRead('catalog.get_default_category', { immediate: false })

const collectionOptions = computed(() => {
  const names = collectionSearch.results.data ?? []
  const query = collectionQuery.value.trim()
  const listed = collection.value && !query && !names.includes(collection.value) ? [collection.value, ...names] : names
  const groups = [
    {
      key: 'collections',
      group: query ? __('Your categories') : '',
      hideLabel: !query,
      options: [
        ...listed.map((name) => ({ label: name, value: name })),
        {
          type: 'custom',
          key: 'no-collection',
          label: __('No category matches'),
          slot: 'no-match',
          disabled: true,
          condition: () => Boolean(query) && !listed.length,
          onClick: () => {},
        },
      ],
    },
  ]
  if (query && !listed.some((name) => sameName(name, query))) {
    groups.unshift({
      key: 'create',
      group: '',
      hideLabel: true,
      options: [
        {
          type: 'custom',
          key: 'create-collection',
          label: __('Create category'),
          slot: 'create',
          icon: 'lucide-plus',
          onClick: () => createCollection(query),
        },
      ],
    })
  }
  if (!suggestedCategories.value.length) return groups
  const suggested = suggestedCategories.value.map((name) => ({
    type: 'custom',
    key: `suggested-${name}`,
    label: name,
    onClick: () => createCollection(name),
  }))
  return [...groups, { key: 'suggested', group: __('Suggested'), options: suggested }]
})

const collectionPlaceholder = computed(() =>
  titleCategory.value ? __('{0} (suggested)', [getShelfName(titleCategory.value)]) : __('Pick or create a category'),
)

function pickCollection(name) {
  if ((name ?? '') !== collection.value) optionRows.value = optionRows.value.filter((row) => row.values.length)
  collection.value = name ?? ''
  collectionPicked.value = Boolean(name)
}

const lookedUpCollection = ref('')
const collectionLookup = useAdminRead('catalog.get_categories', {
  immediate: false,
  params: () => ({ search_text: lookedUpCollection.value }),
})

async function findCollection(name) {
  lookedUpCollection.value = name
  await collectionLookup.reload()
  return (collectionLookup.data ?? []).find((existing) => sameName(existing, name)) ?? ''
}

async function createCollection(name) {
  const existing = await findCollection(name)
  if (!existing) newCollection.value = name
  pickCollection(existing || name)
}

const TITLE_MATCH_DEBOUNCE_MS = 300

async function matchTitle(text) {
  if (!addProduct.open) return
  const { category, choices } = text.trim()
    ? await findTitleStoreCategory(text)
    : { category: null, choices: [] }
  if (title.value !== text) return
  titleChoices.value = choices
  const collections = storeCollections.data ?? []
  const titleCollection = collectionPicked.value ? collection.value : findTitleCollection(collections, text)
  const isFinerThanCollection = !titleCollection || category?.position > getCollectionPosition(titleCollection, text)
  titleCategory.value = isFinerThanCollection ? category : null
  if (collectionPicked.value) return
  const match = titleCollection || (category && collections.find((name) => sameName(name, getShelfName(category))))
  if (match) collection.value = match
  else if (category) collection.value = ''
  else if (!collection.value) collection.value = defaultCollectionRequest.data ?? ''
}

const isOptionRow = (row) =>
  typeof row?.attribute === 'string' && Array.isArray(row.values) && row.values.every((value) => typeof value === 'string')

async function loadForm() {
  titleError.value = ''
  titleCategory.value = null
  titleChoices.value = []
  optionRows.value = optionRows.value
    .filter(isOptionRow)
    .slice(0, MAX_PRODUCT_OPTIONS)
    .map((row) => ({ attribute: row.attribute, values: row.values, open: false, isNew: row.isNew === true }))
  const restored = collection.value
  const isKnown = async (name) => name === newCollection.value || (await findCollection(name)) === name
  if (restored && isDirty.value && (await isKnown(restored))) {
    matchTitle(title.value)
    return
  }
  collectionPicked.value = false
  if (!addProduct.open || collection.value !== restored) return
  collection.value = ''
  await defaultCollectionRequest.reload()
  if (addProduct.open && !collection.value) collection.value = defaultCollectionRequest.data ?? ''
  matchTitle(title.value)
}

watch(
  () => addProduct.open,
  (open) => {
    if (!open) return
    captureEvent('add_product_dialog_opened')
    loadCollections()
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
  if (!collection.value) return __('Pick a category to continue.')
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
    category: collection.value,
    new_category: collection.value === newCollection.value ? newCollection.value : null,
    collections: collections.value,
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
  if (collection.value === newCollection.value) storeCollections.reload()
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
    :loading="createAction.loading"
    :reason="missingReason"
    :note="__('Saved, but not published yet. You add photos next.')"
    :dismissible="!pickerOpen"
    :dirty="isDirty"
    keeps-draft
    @submit="submit"
    @discard="discardDraft"
  >
    <div class="md:grid md:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)] md:items-start md:gap-6">
      <div class="min-w-0 space-y-5">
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
          :label="__('Category')"
          :description="__('Where ERPNext files this product, like {0} or {1}. A new category also gets a collection.', storeExamples.collections)"
          :placeholder="collectionPlaceholder"
          :options="collectionOptions"
          :filterable="false"
          :loading="collectionSearch.results.loading && !collectionSearch.results.data"
          :empty-text="__('No categories yet. Type a name to create one.')"
          required
          @update:model-value="pickCollection"
        >
          <template #item-create="{ query }">{{ __('Create category “{0}”', [query.trim()]) }}</template>
          <template #item-no-match="{ query }">
            <span class="text-p-sm text-ink-gray-5">
              {{ __('None match “{0}”. Create it above or pick one later.', [query.trim()]) }}
            </span>
          </template>
        </Combobox>

        <TagMultiSelect
          v-model="collections"
          class="w-full"
          :label="__('Collections')"
          :description="__('Optional. The category’s own collection is added for you.')"
          :placeholder="__('Add a collection')"
          :options="storeCollectionOptions"
        />

        <section class="space-y-3 rounded-4 border border-outline-gray-1 p-4">
          <h3 class="text-base-semibold text-ink-gray-8">{{ __('Options') }}</h3>
          <OptionRows
            v-model="optionRows"
            v-model:picker-open="optionPickerOpen"
            reorderable
            :summary="summary"
            :suggested-options="suggestedOptions"
            :suggested-for="suggestedFor"
          />
        </section>
      </div>

      <!-- Below md the dialog is too narrow for a page beside the form; Group by alone carries it there. -->
      <NewProductPreview
        class="hidden md:sticky md:top-0 md:block"
        :title="title"
        v-model:price="price"
        v-model:original-price="originalPrice"
        :collection="collection"
        :option-rows="optionRows"
      />
    </div>
  </FormDialog>
</template>
