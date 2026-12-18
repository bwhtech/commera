<script setup>
import { isStorefrontPublished } from '../data/storefront'
import { listRoute } from '../utils/useListQuery'
import { computed, nextTick, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { useEventListener, useResizeObserver } from '@vueuse/core'
import { usePageQuery } from '../utils/pageWidth'
import { Alert, Breadcrumbs, Button, Dropdown, ScrollArea, Skeleton, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import StatusBadge from '../components/StatusBadge.vue'
import VariantEditor from '../components/VariantEditor.vue'
import ProductShipping from '../components/product/ProductShipping.vue'
import ProductBasics from '../components/product/ProductBasics.vue'
import ProductPhotos from '../components/product/ProductPhotos.vue'
import ProductPricing from '../components/product/ProductPricing.vue'
import ProductOrganization from '../components/product/ProductOrganization.vue'
import ProductTax from '../components/product/ProductTax.vue'
import ProductSummaryPanel from '../components/product/ProductSummaryPanel.vue'
import ProductNeedsStock from '../components/product/ProductNeedsStock.vue'
import ProductSectionNav from '../components/product/ProductSectionNav.vue'
import { hasNoStock, lowStockRows, unitsToShip } from '../components/product/productDetail'
import PluginActionDialog from '../components/PluginActionDialog.vue'
import PluginSlot from '../components/PluginSlot.vue'
import { useAdminRead, useAdminAction, trySubmit } from '../data/api'
import { errorMessage } from '../data/errors'
import { erpnextLink } from '../data/erpnext'
import { priceRange } from '../data/format'
import {
  SPEC_FIELDS,
  hasPrice,
  originalPriceError,
  priceInputRates,
  priceInputs,
  productOptions,
  sharedValues,
  useProductStats,
  titleLengthError,
} from '../data/product'
import { changedFields, rebaseDraft, storedDraft } from '../data/productDraft'
import { useRecordPlugins } from '../data/recordPlugins'
import RecordActivity from '../components/RecordActivity.vue'
import { __ } from '../data/translation'
import { confirmLeave } from '../utils/confirmLeave'
import { useIsMobile } from '../utils/useIsMobile'
import { asDropdownOptions, buildProductActions, storefrontUrl } from '../ia/productActions'

const route = useRoute()
const router = useRouter()

// Edits the product form makes, next to comments; stock and price live on other records.
const PRODUCT_ACTIVITY = ['comment', 'attachment_log', { version: ['item_name', 'description', 'disabled'] }]

const productRequest = useAdminRead('catalog.get_product', {
  params: () => ({ item_template: route.params.id }),
  refetch: true,
})

// The server's answer only. What the merchant is typing lives in `draft` below, so the reload
// every photo, option, price and stock write triggers can never overwrite it.
const product = computed(() => {
  const data = productRequest.data
  if (!data) return null
  const isLive = data.variants.some((variant) => variant.is_published)
  return {
    id: data.name,
    title: data.title,
    description: data.description,
    collections: data.collections,
    category: data.category,
    product_type: data.product_type,
    status: data.disabled ? 'archived' : isLive ? 'live' : 'draft',
    restock_level: data.restock_level,
    variants: data.variants,
    size_order: data.size_order,
    option_attribute: data.option_attribute,
    options: data.options,
    can_edit_options: data.can_edit_options,
    recent_sales: data.recent_sales,
    tax: data.tax,
  }
})

// A second reload while one is in flight aborts the first mid-body, and frappe-ui's fetch logs that
// abort as a "programming error". Writes here land in quick runs (a photo removed, then its undo; a
// stock receipt, then a cover change), so a reload asked for during one runs once after it instead.
let reloadQueued = false
function reloadProduct() {
  if (productRequest.loading) {
    reloadQueued = true
    return
  }
  productRequest.reload()
}
watch(
  () => productRequest.loading,
  (loading) => {
    if (loading || !reloadQueued) return
    reloadQueued = false
    productRequest.reload()
  },
)

const isLive = computed(() => product.value?.status === 'live')
const stats = useProductStats(product)

// No color and no size: the product sells as one item, so its price and stock are edited on the
// page instead of through a variant named after the placeholder.
function isSingleItem(data) {
  const { options, sizes } = productOptions(data)
  return !options.length && !sizes.length && data.variants.length === 1 && data.variants[0].sizes.length === 1
}

const singleItem = computed(() => (product.value && isSingleItem(product.value) ? product.value.variants[0] : null))
const hasSizes = computed(() => Boolean(product.value?.variants.some((variant) => variant.sizes.length)))

const BASIC_FIELDS = ['title', 'description', 'category', 'collections', 'tax_template', 'gst_hsn_code']
const PRICE_FIELDS = ['price', 'originalPrice']

const allSizes = (data) => data.variants.flatMap((variant) => variant.sizes)
const shared = computed(() => (product.value ? sharedValues(allSizes(product.value)) : { values: {}, varies: [] }))

function storedValues(data) {
  const { values } = sharedValues(allSizes(data))
  const fields = [...BASIC_FIELDS, ...SPEC_FIELDS]
  let draftValues = { ...data, tax_template: data.tax?.tax_template ?? '', gst_hsn_code: data.tax?.gst_hsn_code ?? '', ...values }
  if (isSingleItem(data)) {
    draftValues = { ...draftValues, ...priceInputs(data.variants[0].sizes[0]) }
    fields.push(...PRICE_FIELDS)
  }
  return storedDraft(draftValues, fields)
}

const stored = ref(null)
const draft = ref(null)
const draftProductId = ref(null)

watch(
  () => productRequest.data,
  (data) => {
    if (!data) return
    const next = storedValues(data)
    if (draftProductId.value === data.name) {
      draft.value = rebaseDraft(draft.value, stored.value, next)
    } else {
      draft.value = storedDraft(next, Object.keys(next))
      draftProductId.value = data.name
    }
    stored.value = next
  },
  { immediate: true },
)

const changed = computed(() => (draft.value ? changedFields(draft.value, stored.value) : []))
const isDirty = computed(() => changed.value.length > 0)

const titleError = computed(() =>
  draft.value?.title.trim() ? titleLengthError(draft.value.title) : __('Enter a title.'),
)
const priceError = computed(() =>
  changed.value.includes('price') && !hasPrice(draft.value.price) ? __('Enter a price above zero.') : '',
)
const originalPriceMessage = computed(() =>
  changed.value.some((field) => PRICE_FIELDS.includes(field)) ? originalPriceError(draft.value) : '',
)
const hasErrors = computed(() => Boolean(titleError.value || priceError.value || originalPriceMessage.value))

const updateAction = useAdminAction('catalog.update_product')
const priceAction = useAdminAction('catalog.set_variant_price')
const allVariantsAction = useAdminAction('catalog.save_all_variant_values')
const publishAction = useAdminAction('catalog.set_product_published')
const saving = ref(false)

// Writes only the fields that changed. The prices go first: a refused price must not leave the
// title saved and the merchant unsure which half went through.
async function save() {
  if (!isDirty.value || hasErrors.value || saving.value) return
  const submitted = { ...draft.value }
  const fields = changed.value
  const basics = fields.filter((field) => BASIC_FIELDS.includes(field))
  saving.value = true
  const savedFields = []
  try {
    if (fields.some((field) => PRICE_FIELDS.includes(field))) {
      const priced = await trySubmit(priceAction, {
        style_attribute_variant: singleItem.value.name,
        ...priceInputRates(submitted),
      })
      if (!priced) return
      savedFields.push(...PRICE_FIELDS)
    }
    const specFields = fields.filter((field) => SPEC_FIELDS.includes(field))
    if (specFields.length) {
      const applied = await trySubmit(allVariantsAction, {
        item_template: product.value.id,
        ...Object.fromEntries(specFields.map((field) => [field, Number(submitted[field]) || 0])),
      })
      if (!applied) return
      savedFields.push(...specFields)
    }
    if (basics.length) {
      const updated = await trySubmit(updateAction, {
        item_template: product.value.id,
        ...Object.fromEntries(basics.map((field) => [field, submitted[field]])),
      })
      if (!updated) return
      savedFields.push(...basics)
    }
    toast.success(__('Saved'))
  } finally {
    // What was written becomes the stored base, so the reload below rebases those fields clean
    // while anything typed during the request stays a change.
    if (savedFields.length) {
      stored.value = { ...stored.value, ...Object.fromEntries(savedFields.map((field) => [field, submitted[field]])) }
      reloadProduct()
    }
    saving.value = false
    // A refused Save keeps Save on screen, but its spinner disabled it and the browser dropped focus
    // to the page; a keyboard user gets it back, as after a refused Publish.
    if (isDirty.value) refocus(saveButton)
  }
  // Reached only when every write took (a refusal returns above); with nothing typed meanwhile,
  // Save and Discard are gone from the header.
  if (!isDirty.value) {
    draftVersion.value += 1
    focusMoreActions()
  }
}

// Save and Discard leave the header as they finish (the header swaps them for the status button),
// so the button that had focus unmounts and focus would fall to the page. It goes to More actions:
// not to Publish, where a second Enter would publish with no confirmation.
const moreActionsButton = ref(null)
// A reset or saved draft starts its form afresh: see ProductPricing's PriceFields key.
const draftVersion = ref(0)

async function focusMoreActions() {
  await nextTick()
  if (document.activeElement && document.activeElement !== document.body) return
  moreActionsButton.value?.$el?.focus({ preventScroll: true })
}

function discard() {
  draft.value = storedDraft(stored.value, Object.keys(stored.value))
  draftVersion.value += 1
  focusMoreActions()
}

const leaveUnsaved = () =>
  confirmLeave(__('Discard unsaved changes?'), __('The changes to this product have not been saved.'), __('Discard'))

onBeforeRouteLeave(() => (isDirty.value ? leaveUnsaved() : true))
// Another product opens in this same component, so the leave guard alone never sees it.
onBeforeRouteUpdate((to) => (!isDirty.value || to.params.id === route.params.id ? true : leaveUnsaved()))
useEventListener(window, 'beforeunload', (event) => {
  if (isDirty.value) event.preventDefault()
})

// The server skips a color that is not ready rather than refusing, so a product is publishable once
// one color has none of its blockers (catalog.get_publish_blockers).
const publishBlocker = computed(() => {
  if (!product.value || isLive.value || product.value.status === 'archived') return ''
  const variants = product.value.variants
  if (variants.some((variant) => !variant.blockers?.length)) return ''
  return variants[0]?.blockers?.[0] ?? __('Add a size before you publish.')
})

// publishBlocker reads the first color, so the price link follows that same color.
const isMissingPrice = computed(() => {
  const sizes = publishBlocker.value ? product.value.variants[0].sizes : []
  return sizes.length > 0 && sizes.some((size) => !hasPrice(priceInputs(size).price))
})

const variantEditor = ref(null)

// A product sold as one item has its Price on the page, so Price takes focus. Otherwise each color
// has its own price, and VariantEditor opens the first one the publish check stops on: in its
// dialog on a phone, which hides the price column, and in its row's inline editor from sm up.
// Focusing a closed price trigger instead left a pointer click with no ring and nothing open.
function goToPrice() {
  if (!singleItem.value) {
    if (!isMobile.value) document.getElementById('product-variants')?.scrollIntoView({ block: 'start' })
    variantEditor.value?.openFirstUnpriced()
    return
  }
  const section = document.getElementById('product-pricing')
  section?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  section?.querySelector('input')?.focus({ preventScroll: true })
}

// Gray subtle, not the Alert's default amber label: amber ink on the Alert's gray-1 surface measures
// 3.0:1 in light mode. Naming a variant and theme is what makes frappe-ui skip that override.
const addPriceAction = computed(() =>
  isMissingPrice.value ? { label: __('Add price'), variant: 'subtle', theme: 'gray', onClick: goToPrice } : undefined,
)

// The status button shows a spinner while its request runs, and the browser drops focus from a
// disabled button to the page. Once it settles, a keyboard user is handed back to the same button
// (now Unpublish, Publish or Restore); a click elsewhere meanwhile keeps its own focus.
const statusButton = ref(null)

const saveButton = ref(null)

async function refocus(button) {
  await nextTick()
  if (document.activeElement && document.activeElement !== document.body) return
  button.value?.$el?.focus({ preventScroll: true })
}

// Unpublish is in More actions, so after it focus goes back to that menu's button.
const refocusStatusButton = () => refocus(statusButton.value ? statusButton : moreActionsButton)

async function togglePublish() {
  const publish = !isLive.value
  const toggled = await trySubmit(publishAction, { item_template: product.value.id, publish })
  refocusStatusButton()
  if (!toggled) return
  const result = publishAction.data
  reloadProduct()
  if (result.skipped.length) {
    const options = result.skipped.map((skipped) => skipped.option).join(', ')
    const reasons = [...new Set(result.skipped.flatMap((skipped) => skipped.blockers))].join('. ')
    toast.warning(__('Published, except {0}. {1}.', [options, reasons]))
  } else {
    toast.success(publish ? publicationLabel.value : __('Not published. Shoppers cannot see it.'))
  }
}

async function toggleArchive() {
  const disabled = product.value.status !== 'archived'
  const saved = await trySubmit(updateAction, { item_template: product.value.id, disabled: disabled ? 1 : 0 })
  refocusStatusButton()
  if (!saved) return
  toast.success(disabled ? __('Archived') : __('Restored'))
  reloadProduct()
}

// Restore, Unpublish and Publish are one button whose label and action follow the status, so the
// element that was pressed is the one that stays: three v-if buttons swapped on every toggle, and
// the pressed one unmounted with keyboard focus inside it.
const statusAction = computed(() => {
  if (product.value?.status === 'archived') {
    return { label: __('Restore'), icon: 'lucide-archive-restore', variant: 'subtle', loading: updateAction.loading, disabled: false, onClick: toggleArchive }
  }
  if (isLive.value) {
    return { label: __('Unpublish'), icon: 'lucide-eye-off', variant: 'subtle', loading: publishAction.loading, disabled: false, onClick: togglePublish }
  }
  return {
    label: __('Publish'),
    icon: 'lucide-eye',
    variant: 'solid',
    loading: publishAction.loading,
    disabled: Boolean(publishBlocker.value),
    onClick: togglePublish,
  }
})

const actions = computed(() =>
  product.value
    ? buildProductActions(product.value, router, {
        onToggleArchive: toggleArchive,
        onReload: reloadProduct,
        // A menu item unmounts with its menu, so a dialog it opened returns focus to the menu's button.
        returnFocus: () => moreActionsButton.value?.$el?.focus({ preventScroll: true }),
      })
    : { groups: [] },
)

const { cards, actionGroup, openAction, record, reload: reloadPlugins } = useRecordPlugins(
  'product',
  'Item',
  () => route.params.id,
  { onReload: reloadProduct },
)

const hasRail = usePageQuery('(min-width: 1280px)')

// Unpublish takes the product off sale, so it waits in More actions rather than leading the header.
const statusGroup = computed(() =>
  isLive.value
    ? { group: __('Status'), options: [{ label: statusAction.value.label, icon: statusAction.value.icon, onClick: statusAction.value.onClick }] }
    : null,
)
// The full record in ERPNext is a last resort for a small shop owner, so it comes last.
const erpnextGroup = computed(() => ({
  group: 'ERPNext',
  hideLabel: true,
  options: [
    {
      label: __('Open in ERPNext'),
      icon: 'lucide-external-link',
      onClick: () => window.open(erpnextLink('Item', product.value.id), '_blank', 'noopener'),
    },
  ],
}))
const moreActions = computed(() =>
  [statusGroup.value, ...asDropdownOptions(actions.value.groups), actionGroup.value, erpnextGroup.value].filter(Boolean),
)

// A live product with sizes out or running low leads with Add stock: that is the work it is asking for.
const needsStockRows = computed(() => (isLive.value ? lowStockRows(product.value) : []))
const productPricing = ref(null)

function openStock(row) {
  if (singleItem.value) {
    document.getElementById('product-pricing')?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    productPricing.value?.openAddStock()
  } else variantEditor.value?.openAddStock(row?.id)
}

// A product with no stock at all gets every size in one Add stock; otherwise the emptiest size first.
const addStockFromHeader = () => openStock(hasNoStock(product.value) ? null : needsStockRows.value[0])

const sections = computed(() =>
  [
    { id: 'product-details', label: __('Details') },
    product.value.variants.length && { id: 'product-photos', label: __('Photos') },
    singleItem.value && { id: 'product-pricing', label: __('Price and stock') },
    (product.value.options?.length || product.value.can_edit_options) && { id: 'product-options', label: __('Options') },
    product.value.options?.length && { id: 'product-variants', label: __('Variants') },
    hasSizes.value && { id: 'product-shipping', label: __('Shipping') },
    !hasRail.value && { id: 'product-collections', label: __('Collections') },
    !hasRail.value && { id: 'product-tax', label: __('Tax') },
    { id: 'product-activity', label: __('Activity') },
  ].filter(Boolean),
)

const storeUrl = computed(() => (product.value ? storefrontUrl(product.value) : null))
const openStore = () => window.open(storeUrl.value, '_blank', 'noopener')

const publicationLabel = computed(() => {
  if (!isStorefrontPublished.value) return __('Published · Store private')
  return stats.value.onHand > 0 ? __('Published') : __('Published · Sold out')
})
const statusLabels = { draft: __('Not published'), archived: __('Archived') }

const isMobile = useIsMobile()
const phoneTitle = ref(null)
const isTitleCut = ref(false)
useResizeObserver(phoneTitle, ([entry]) => (isTitleCut.value = entry.target.scrollWidth > entry.target.clientWidth))
const breadcrumbs = computed(() => [{ label: __('Products'), route: listRoute('/products') }, { label: product.value.title }])

// Below xl the rail is hidden, so the two numbers a seller looks for first ride along at the top,
// except on a product sold as one item, whose Price and stock card already shows them.
const showsGlance = computed(() => !hasRail.value && !singleItem.value)
// Zero reads "0 in stock", as on the variant rows and in stockLabel().
const glance = computed(() =>
  [
    __('{0} · {1} in stock', [priceRange(stats.value.priceLow, stats.value.priceHigh), stats.value.onHand]),
    stats.value.committed && unitsToShip(stats.value.committed),
  ]
    .filter(Boolean)
    .join(' · '),
)

// Another product opening in this component needs no reload of its own: `refetch` re-runs the read
// when its params change, and a second request here would abort that one.

// A deleted item, a typo in the URL and a permission refusal all settle the same
// way — a finished request holding no product — so the wording is chosen from
// whether the request also kept an error. §2: useAdminRead already toasted that
// error; it is read here to word the page, never to toast it a second time.
const loadFailure = computed(() =>
  productRequest.error
    ? {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this product'),
        description: errorMessage(productRequest.error),
      }
    : {
        icon: 'lucide-search-x',
        title: __('Product not found'),
        description: __('No product matches {0}. It may have been deleted or renamed.', [route.params.id]),
      },
)
</script>

<template>
  <template v-if="product && draft">
    <AppPageHeader :title="product.title" :back-to="listRoute('/products')">
      <template #title>
        <!-- A phone has the back button instead of breadcrumbs; the body repeats a title cut short here. -->
        <h1 v-if="isMobile" ref="phoneTitle" class="min-w-0 truncate text-lg-semibold text-ink-gray-8" dir="auto">
          {{ product.title }}
        </h1>
        <Breadcrumbs v-else class="min-w-0" :items="breadcrumbs" />
        <span v-if="isLive" class="ms-1 inline-flex shrink-0 items-center gap-1 rounded-full bg-surface-gray-2 px-2 py-1 text-xs text-ink-gray-7">
          <span v-if="!isStorefrontPublished" class="lucide-lock size-3" aria-hidden="true" />
          {{ publicationLabel }}
        </span>
        <StatusBadge
          v-else
          class="ms-1 shrink-0"
          :status="product.status"
          :label="statusLabels[product.status]"
        />
        <Button
          v-if="storeUrl"
          class="shrink-0 max-sm:hidden"
          variant="ghost"
          icon="lucide-external-link"
          :label="isLive && isStorefrontPublished ? __('View on store') : __('Preview on store')"
          :tooltip="isLive && isStorefrontPublished ? __('View on store') : __('Preview on store')"
          @click="openStore"
        />
      </template>
      <template #actions>
        <!-- align="end": start-aligned, the menu overran the window and frappe-ui's collision
             handling pushed it flush against the screen edge. -->
        <Dropdown :options="moreActions" align="end">
          <Button ref="moreActionsButton" icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
        <template v-if="isDirty">
          <span v-if="hasErrors" class="hidden text-p-sm text-ink-red-7 md:inline">
            {{ __('Fix the highlighted fields to save.') }}
          </span>
          <Button :label="__('Discard')" variant="subtle" theme="gray" :disabled="saving" @click="discard" />
          <Button
            ref="saveButton"
            :label="__('Save')"
            variant="solid"
            theme="gray"
            :loading="saving"
            :disabled="hasErrors"
            @click="save"
          />
        </template>
        <!-- Publish and Restore are what a draft or an archived product is waiting for; a live one
             leads with Add stock when sizes need it, and otherwise needs nothing pressed. -->
        <Button
          v-else-if="!isLive"
          ref="statusButton"
          :label="statusAction.label"
          :variant="statusAction.variant"
          theme="gray"
          :loading="statusAction.loading"
          :disabled="statusAction.disabled"
          @click="statusAction.onClick"
        />
        <Button
          v-else-if="needsStockRows.length"
          :label="__('Add stock')"
          icon-left="lucide-package-plus"
          variant="solid"
          theme="gray"
          @click="addStockFromHeader"
        />
      </template>
    </AppPageHeader>

    <!-- Two panes, each with its own scroll. Not on a phone, where the app's main column scrolls:
         an overflow box there would hold the sticky section links in a pane that never scrolls. -->
    <div class="flex min-h-0 flex-1 sm:overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1 max-sm:!overflow-visible" viewport-class="max-sm:!overflow-visible">
        <PageBody width="narrow">
          <p v-if="isMobile && isTitleCut" class="mb-2 break-words text-xl-semibold text-ink-gray-9" dir="auto">{{ product.title }}</p>
          <ProductSectionNav class="mb-2" :sections="sections" />
          <div v-if="publishBlocker || showsGlance || (!hasRail && isDirty && hasErrors)" class="mb-4 space-y-2">
            <Alert v-if="publishBlocker" theme="amber" :title="publishBlocker" :primary-action="addPriceAction" />
            <!-- red-7, the field errors' red (style.css), so this line and "Enter a title." under it
                 read as one red: red-6 measured 4.84:1 on the dark page. -->
            <p v-if="isDirty && hasErrors" class="text-p-sm text-ink-red-7 md:hidden">
              {{ __('Fix the highlighted fields to save.') }}
            </p>
            <p v-if="showsGlance" class="text-p-sm text-ink-gray-6 tabular-nums">{{ glance }}</p>
            <ProductNeedsStock
              v-if="!hasRail && isLive"
              class="rounded-5 border border-outline-gray-1 px-4 py-3"
              :product="product"
              @open="openStock"
            />
          </div>

          <div class="space-y-6">
            <ProductBasics :draft="draft" :title-error="titleError" />
            <ProductPhotos v-if="product.variants.length" :product="product" @saved="reloadProduct" />
            <ProductPricing
              v-if="singleItem"
              ref="productPricing"
              :key="singleItem.name"
              :product="product"
              :draft="draft"
              :draft-version="draftVersion"
              :price-error="priceError"
              :original-price-error="originalPriceMessage"
              @received="reloadProduct"
            />
            <VariantEditor ref="variantEditor" :product="product" @saved="reloadProduct" />
            <ProductShipping v-if="hasSizes" :draft="draft" :varies="shared.varies" :has-variants="!singleItem" />
            <!-- From xl up it sits at the top of the rail, beside the form. -->
            <ProductOrganization class="xl:hidden" :draft="draft" />
            <ProductTax v-if="!hasRail" :draft="draft" :product="product" />
          </div>

          <!-- Below xl the rail is hidden, so the apps' cards stack under the form instead. -->
          <div v-if="cards.length && !hasRail" class="mt-6 space-y-6">
            <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
          </div>

          <!-- A bare section, as on Order and Customer detail: it is not part of the form. -->
          <div id="product-activity" class="mt-6 scroll-mt-4 pt-2">
            <RecordActivity
              :key="product.id"
              doctype="Item"
              :name="product.id"
              :visible-types="PRODUCT_ACTIVITY"
              :empty-label="__('No comments or changes yet.')"
            />
          </div>
        </PageBody>
      </ScrollArea>

      <aside class="hidden w-72 shrink-0 flex-col border-s border-outline-gray-1 xl:flex">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <ProductOrganization :draft="draft" layout="rail" />
          <ProductTax v-if="hasRail" :draft="draft" :product="product" layout="rail" />
          <ProductSummaryPanel :product="product" :stats="stats" :is-live="isLive" :is-single-item="Boolean(singleItem)" @open-stock="openStock" />
          <PluginSlot v-if="hasRail" :entries="cards" :record="record" frame="rail" @reload="reloadPlugins" />
        </ScrollArea>
      </aside>
    </div>

    <PluginActionDialog v-model:entry="openAction" :record="record" @reload="reloadPlugins" />
  </template>

  <!-- The item code is already in the route, so the header is real from the first
       frame and only the form below waits on the request. The sections are not
       stubbed individually — VariantEditor draws its own placeholders once it has
       a product. -->
  <template v-else-if="productRequest.loading">
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/products')"
      :breadcrumbs="[{ label: __('Products'), route: listRoute('/products') }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 sm:overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1 max-sm:!overflow-visible" viewport-class="max-sm:!overflow-visible">
        <PageBody width="narrow">
          <div class="space-y-6">
            <section v-for="placeholder in 4" :key="placeholder" class="rounded-5 border border-outline-gray-1 p-4">
              <Skeleton class="h-5 w-32 rounded-4" />
              <Skeleton class="mt-1 h-3.5 w-64 rounded-4" />
              <div class="mt-4 grid grid-cols-1 gap-4 sm:grid-cols-2">
                <Skeleton class="h-8 rounded-4" />
                <Skeleton class="h-8 rounded-4" />
              </div>
            </section>
          </div>
        </PageBody>
      </ScrollArea>

      <aside class="hidden w-72 shrink-0 flex-col gap-4 border-s border-outline-gray-1 p-4 xl:flex">
        <Skeleton class="h-4 w-24 rounded-4" />
        <Skeleton class="h-32 w-full rounded-4" />
        <Skeleton class="h-24 w-full rounded-4" />
      </aside>
    </div>
  </template>

  <!-- The request has settled with nothing to show. Without this branch a bad id
       or a refusal falls through every branch above and paints an empty screen. -->
  <template v-else>
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/products')"
      :breadcrumbs="[{ label: __('Products'), route: listRoute('/products') }, { label: route.params.id }]"
    />

    <PageBody width="narrow">
      <EmptyState
        :icon="loadFailure.icon"
        :title="loadFailure.title"
        :description="loadFailure.description"
      >
        <Button :label="__('Back to products')" variant="subtle" theme="gray" route="/products" />
      </EmptyState>
    </PageBody>
  </template>
</template>
