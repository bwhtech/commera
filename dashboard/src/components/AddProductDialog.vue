<script setup>
/**
 * Create a sellable product in one screen: catalog.create_product does the rest
 * (Item template + variants, Style Attribute Configurator, generate_variants, prices).
 * Company, warehouse, price list, UOM and naming series are resolved server-side —
 * this dialog never shows an ERPNext concept the owner did not ask for.
 */
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { Button, Dropdown, ErrorMessage, FormControl, Select, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { useAdminAction, useAdminRead, trySubmit } from '../data/api'
import { addProduct, closeAddProduct } from '../data/addProduct'
import { MAX_PRODUCT_OPTIONS, MAX_PRODUCT_VARIANTS, countVariants } from '../data/optionSizes'
import {
  PLACEHOLDER_ATTRIBUTE,
  PLACEHOLDER_OPTION,
  hasPrice,
  newProductTitleLimit,
  originalPriceError,
  priceInputRates,
  titleLengthError,
} from '../data/product'
import { productRoute } from '../ia/routes'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import AttributeMultiSelect from './AttributeMultiSelect.vue'
import EmptyState from './EmptyState.vue'
import FormDialog from './FormDialog.vue'
import NewCollectionDialog from './NewCollectionDialog.vue'
import PriceFields from './PriceFields.vue'

const router = useRouter()

const title = ref('')
const titleError = ref('')
const price = ref(null)
const originalPrice = ref(null)
const collection = ref('')
const showOptions = ref(false)
// [{ attribute, values, open }], in the order picked: the first one gives each of its values a page.
const optionRows = ref([])
const attributeMenuOpen = ref(false)

// reka guards only Escape by topmost layer, so one outside click dismisses the
// popover and the dialog both; the dialog yields while a picker owns that click.
const pickerOpen = computed(() => attributeMenuOpen.value || optionRows.value.some((row) => row.open))

const collectionsRequest = useAdminRead('catalog.get_collections')
const defaultCollectionRequest = useAdminRead('catalog.get_default_collection')
const collectionOptions = computed(() =>
  (collectionsRequest.data ?? []).map((name) => ({ label: name, value: name })),
)

function clearOptions() {
  showOptions.value = false
  optionRows.value = []
}

async function resetForm() {
  title.value = ''
  titleError.value = ''
  price.value = null
  originalPrice.value = null
  clearOptions()
  collection.value = ''
  collectionsRequest.reload()
  // Preselected where the last product went; an owner who picks another before this answers keeps it.
  await defaultCollectionRequest.reload()
  if (!collection.value) collection.value = defaultCollectionRequest.data ?? ''
}

watch(
  () => addProduct.open,
  (open) => {
    if (open) resetForm()
  },
)

watch(title, () => (titleError.value = ''))

// "New collection" is a NewCollectionDialog over this one, and New option a FormDialog: not frappe-ui's
// dialog.prompt, which stays a centred modal on a phone and drops a typed name to Escape.
const newCollectionOpen = ref(false)

function addCollection() {
  newCollectionOpen.value = true
}

// "New collection" is opened from the Collection list's footer, and that button leaves with the
// list, so closing the child (Cancel, Discard or a create) returns the merchant to Collection.
// frappe-ui's Select exposes focus(), which moves focus to its trigger.
const collectionSelect = ref(null)
const focusCollection = () => collectionSelect.value?.focus({ preventScroll: true })

async function useNewCollection(name) {
  await collectionsRequest.reload()
  collection.value = name
}

// Size is offered like any other attribute here; is_option leaves it out only for Edit options, whose
// second axis it is.
const attributesRequest = useAdminRead('catalog.get_attributes')
const pickableAttributes = computed(() =>
  (attributesRequest.data ?? [])
    .filter((attribute) => attribute.is_option || attribute.name === 'Size')
    .map((attribute) => attribute.name),
)
const canAddOption = computed(() => optionRows.value.length < MAX_PRODUCT_OPTIONS)

function addOptionRow(attribute, values = []) {
  if (!canAddOption.value || optionRows.value.some((row) => row.attribute === attribute)) return
  optionRows.value.push({ attribute, values, open: false })
  // The first pick swaps the empty state's menu for the one under the rows; the unmounted menu never
  // emits its close, so the new one would mount on the stale `true` and open by itself.
  attributeMenuOpen.value = false
}

function removeOptionRow(index) {
  optionRows.value.splice(index, 1)
}

const attributeMenu = computed(() => {
  const unpicked = pickableAttributes.value.filter(
    (name) => !optionRows.value.some((row) => row.attribute === name),
  )
  return [
    ...(unpicked.length
      ? [{ group: __('Options'), hideLabel: true, options: unpicked.map((name) => ({ label: name, onClick: () => addOptionRow(name) })) }]
      : []),
    {
      group: __('New option'),
      hideLabel: true,
      options: [{ label: __('Create new option'), icon: 'lucide-plus', onClick: addAttribute }],
    },
  ]
})

const createAttributeAction = useAdminAction('catalog.create_attribute')
const newOption = reactive({ open: false, name: '', values: '' })

function addAttribute() {
  Object.assign(newOption, { name: '', values: '' })
  newOption.open = true
}

async function saveAttribute() {
  const name = newOption.name.trim()
  if (!name || createAttributeAction.loading) return
  const created = await trySubmit(createAttributeAction, { name, values: newOption.values.trim() || undefined })
  if (!created) return
  newOption.open = false
  await attributesRequest.reload()
  const typedValues = newOption.values.split(',').map((value) => value.trim()).filter(Boolean)
  addOptionRow(createAttributeAction.data.name, [...new Set(typedValues)])
}

const variantCount = computed(() => countVariants(optionRows.value))
const emptyOption = computed(() => optionRows.value.find((row) => !row.values.length))
const tooManyVariants = computed(() => variantCount.value > MAX_PRODUCT_VARIANTS)

const optionsError = computed(() =>
  tooManyVariants.value
    ? __('These options make {0} variants. A product can have at most {1}.', [variantCount.value, MAX_PRODUCT_VARIANTS])
    : '',
)
const summary = computed(() => {
  if (!optionRows.value.length || emptyOption.value) return ''
  const variants = variantCount.value === 1 ? __('1 variant') : __('{0} variants', [variantCount.value])
  return __('{0}. Each {1} gets its own page and photos.', [variants, optionRows.value[0].attribute.toLowerCase()])
})

const priceError = computed(() => originalPriceError({ price: price.value, originalPrice: originalPrice.value }))

// Quiet, so a taken title is said once, on its field. Every other refusal still gets its one toast.
const createAction = useAdminAction('catalog.create_product', {
  quiet: true,
  onError: (error) => {
    if (error?.type !== 'DuplicateEntryError') toast.error(errorMessage(error))
  },
})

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
const titleLimit = computed(() => {
  const [firstOption] = optionRows.value
  return firstOption?.values.length
    ? newProductTitleLimit(firstOption.attribute, firstOption.values)
    : newProductTitleLimit(PLACEHOLDER_ATTRIBUTE, [PLACEHOLDER_OPTION])
})
const shownTitleError = computed(() => titleError.value || titleLengthError(title.value, titleLimit.value))

const missingReason = computed(() => {
  if (!title.value.trim()) return __('Add a title to continue.')
  if (shownTitleError.value) return __('Change the title to continue.')
  if (!hasPrice(price.value)) return __('Enter a price above zero to continue.')
  if (priceError.value) return __('Fix the original price to continue.')
  if (!collection.value) return __('Pick a collection to continue.')
  if (emptyOption.value) return __('Pick at least one {0} to continue.', [emptyOption.value.attribute.toLowerCase()])
  // The full sentence already sits under the options; the footer only says what blocks the button.
  if (tooManyVariants.value) return __('Remove some option values to continue.')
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
    @submit="submit"
  >
    <div class="space-y-5">
      <div ref="titleField">
        <FormControl
          v-model="title"
          :label="__('Title')"
          :placeholder="__('Cotton oversized tee')"
          :error="shownTitleError"
          required
        />
      </div>

      <PriceFields
        v-model:price="price"
        v-model:original-price="originalPrice"
        :original-price-error="priceError"
      />

      <Select
        ref="collectionSelect"
        v-model="collection"
        :label="__('Collection')"
        :description="__('Collections group products in your store, like Shirts or Candles.')"
        :placeholder="__('Select a collection')"
        :options="collectionOptions"
        :empty-text="__('No collections yet')"
        required
      >
        <template #footer="{ close }">
          <div class="border-t border-outline-gray-1 p-1.5">
            <Button
              class="w-full justify-start"
              variant="ghost"
              icon-left="lucide-plus"
              :label="__('New collection')"
              @click="close(); addCollection()"
            />
          </div>
        </template>
      </Select>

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

        <EmptyState
          v-if="!optionRows.length"
          compact
          icon="lucide-list-plus"
          :title="__('No options yet')"
          :description="__('Add options like color or storage, up to {0}.', [MAX_PRODUCT_OPTIONS])"
        >
          <Dropdown v-model:open="attributeMenuOpen" :options="attributeMenu">
            <Button class="mt-1.5" icon-left="lucide-plus" :label="__('Add option', null, 'Product option')" />
          </Dropdown>
        </EmptyState>

        <template v-else>
          <div v-for="(row, index) in optionRows" :key="row.attribute" class="flex items-end gap-2">
            <AttributeMultiSelect
              v-model="row.values"
              v-model:open="row.open"
              class="min-w-0 flex-1"
              :attribute="row.attribute"
              :label="row.attribute"
              :placeholder="__('Pick or type a {0}', [row.attribute.toLowerCase()])"
            />
            <Button
              variant="ghost"
              icon="lucide-x"
              :aria-label="__('Remove {0}', [row.attribute])"
              @click="removeOptionRow(index)"
            />
          </div>

          <Dropdown v-if="canAddOption" v-model:open="attributeMenuOpen" :options="attributeMenu">
            <Button class="-ms-2" variant="ghost" icon-left="lucide-plus" :label="__('Add option', null, 'Product option')" />
          </Dropdown>

          <ErrorMessage v-if="optionsError" :message="optionsError" />
          <p v-else-if="summary" class="text-p-sm text-ink-gray-7 tabular-nums">{{ summary }}</p>
        </template>
      </section>
    </div>
  </FormDialog>

  <NewCollectionDialog v-model:open="newCollectionOpen" :return-focus="focusCollection" @created="useNewCollection" />

  <FormDialog
    v-model:open="newOption.open"
    size="md"
    :title="__('New option')"
    :description="__('Adds an option every product in your store can use.')"
    :primary-label="__('Add option', null, 'Product option')"
    :primary-disabled="!newOption.name.trim()"
    :reason="newOption.name.trim() ? '' : __('Enter a name to continue.')"
    :loading="createAttributeAction.loading"
    :dirty="Boolean(newOption.name.trim() || newOption.values.trim())"
    @submit="saveAttribute"
  >
    <div class="space-y-4">
      <FormControl
        v-model="newOption.name"
        :label="__('Name')"
        :placeholder="__('Material')"
        required
        @keydown.enter.prevent="saveAttribute"
      />
      <FormControl
        v-model="newOption.values"
        :label="__('Values')"
        :placeholder="__('Cotton, Linen')"
        :description="__('Separate values with commas.')"
        @keydown.enter.prevent="saveAttribute"
      />
    </div>
  </FormDialog>
</template>
