<script setup>
/**
 * One color: its price, which every size under it shares, its sizes' stock and its photos.
 */
import { computed, nextTick, ref, watch } from 'vue'
import { Button, toast } from 'frappe-ui'
import FormDialog from './FormDialog.vue'
import ImageFilePicker from './ImageFilePicker.vue'
import PriceFields from './PriceFields.vue'
import VariantMedia from './VariantMedia.vue'
import EditableStock from './product/EditableStock.vue'
import { useIsMobile } from '../utils/useIsMobile'
import { useAdminAction, trySubmit } from '../data/api'
import { usePriceDraft } from '../data/priceDraft'
import { addPhotosLabel, useAddVariantPhotos } from '../data/variantPhotos'
import { colorLabel, groupSizes, isSizesOnly, priceScopeHint, priceUpdatedMessage, rowOptionsLabel, sizeTitle, stockRows } from '../data/variants'
import { __ } from '../data/translation'

const props = defineProps({
  variant: { type: Object, default: null },
  product: { type: Object, required: true },
  // Opened by the page's Add price on a phone: the seller came to type a price, so Price takes focus
  // and its keyboard rather than the sheet itself.
  focusPrice: { type: Boolean, default: false },
  // Opened from Needs stock: the size the seller came to restock, marked, with its Add stock focused.
  focusSize: { type: String, default: '' },
})

const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['saved', 'add-stock'])
const tracksStock = computed(() => props.product.tracks_stock !== false)
// Its price is its amount, edited under Options, so only its photos are left to edit here.
const isGiftCard = computed(() => props.product.is_gift_card)

const draft = usePriceDraft(() => props.variant?.sizes?.[0])
const { price, originalPrice, priceError, originalError, isChanged } = draft

// Loaded on open or for a different color only: a photo upload reloads the product mid-edit, and
// a trip to Add stock comes back here, and neither may wipe a price typed but not yet saved.
watch(
  [open, () => props.variant?.name],
  () => {
    if (open.value && props.variant) draft.start(props.variant.name)
  },
  { immediate: true },
)

const sizesOnly = computed(() => Boolean(props.variant && isSizesOnly(props.variant)))
// A sizes-only product has one hidden color, so the dialog is about all its sizes. Like "Black /
// Color of <product>", the title names what is edited and the line under it names the product.
const title = computed(() => {
  if (!props.variant) return ''
  return sizesOnly.value ? __('All variants') : colorLabel(props.variant)
})
const description = computed(() => {
  if (sizesOnly.value) return __('Variants of {0}', [props.product.title])
  return __('{0} of {1}', [props.product.option_attribute, props.product.title])
})
const priceHint = computed(() => (props.variant ? priceScopeHint(props.variant) : ''))

const sizes = computed(() => (props.variant ? groupSizes(props.variant) : []))
// A touch screen has no hover to need it, and a tooltip opened by focus would cover the row above.
const isMobile = useIsMobile()

const blockedReason = computed(() => priceError.value || originalError.value)
// Save price writes only the price; photos and stock save on their own. So a dialog with the price
// untouched has nothing for it to do, and the footer says so, or says what a color with no price
// needs. The fields turn red only once the seller has typed: a color opened to add its first
// price is not an error yet.
const saveReason = computed(() =>
  isChanged.value ? blockedReason.value : priceError.value || __('Nothing has changed yet.'),
)

const priceField = ref(null)
watch(open, async (isOpen) => {
  if (!isOpen || !props.focusPrice) return
  // A frame after mount: the dialog (or sheet) takes focus on open itself, and would take it back.
  await nextTick()
  requestAnimationFrame(() => priceField.value?.$el?.querySelector('input')?.focus())
})

// The dialog puts focus on its first field, Price, once it has opened; the size's Add stock takes it
// from there. Waiting for that, rather than a fixed frame, keeps Price from taking it back.
const sizeRows = ref(null)
function focusSizeButton(framesLeft = 30) {
  const button = sizeRows.value?.querySelector(`[data-size="${CSS.escape(props.focusSize)}"] [data-add-stock]`)
  if (button && sizeRows.value.closest('[role="dialog"]')?.contains(document.activeElement)) {
    button.focus({ preventScroll: true })
    button.scrollIntoView({ block: 'nearest' })
  } else if (framesLeft) requestAnimationFrame(() => focusSizeButton(framesLeft - 1))
}
watch(open, (isOpen) => {
  if (isOpen && props.focusSize) nextTick(() => focusSizeButton())
})

const priceAction = useAdminAction('catalog.set_variant_price')

async function save() {
  if (priceAction.loading || saveReason.value) return
  const saved = await trySubmit(priceAction, { style_attribute_variant: props.variant.name, ...draft.rates.value })
  if (!saved) return
  open.value = false
  toast.success(priceUpdatedMessage(props.variant))
  emit('saved')
}

// The site's images take over the dialog's body, with Back to the fields, which stay mounted so a
// typed price is kept.
const choosingFiles = ref(false)
const pickedFiles = ref([])
const { addAction, addPhotos } = useAddVariantPhotos(() => props.variant)
watch(open, () => (choosingFiles.value = false))

// The control that switched the body leaves with it, so focus goes to the same place in the new one.
const filePanel = ref(null)
const variantMedia = ref(null)
watch(choosingFiles, async (isChoosing) => {
  pickedFiles.value = []
  await nextTick()
  if (isChoosing) filePanel.value?.querySelector('button')?.focus()
  else variantMedia.value?.focusAdd()
})

async function addPickedFiles() {
  if (addAction.loading || !pickedFiles.value.length) return
  if (!(await addPhotos(pickedFiles.value))) return
  choosingFiles.value = false
  emit('saved')
}

const primary = computed(() => {
  if (choosingFiles.value) {
    return {
      label: addPhotosLabel(pickedFiles.value.length),
      reason: pickedFiles.value.length ? '' : __('Choose at least one photo.'),
      loading: addAction.loading,
      submit: addPickedFiles,
    }
  }
  if (isGiftCard.value) return { label: __('Done'), reason: '', loading: false, submit: () => (open.value = false) }
  return { label: __('Save price'), reason: saveReason.value, loading: priceAction.loading, submit: save }
})

// Steps out to Add stock and is reopened after it, so the price draft is held, not saved.
function addStock(rows) {
  draft.hold(props.variant.name)
  open.value = false
  emit('add-stock', rows)
}
</script>

<template>
  <FormDialog
    v-if="variant"
    v-model:open="open"
    :title="title"
    :description="description"
    :primary-label="primary.label"
    :primary-disabled="Boolean(primary.reason)"
    :reason="primary.reason"
    :loading="primary.loading"
    :dirty="isChanged"
    @submit="primary.submit()"
  >
    <div v-if="choosingFiles" ref="filePanel" class="space-y-3">
      <Button
        class="-ms-2"
        variant="ghost"
        icon-left="lucide-chevron-left rtl:-scale-x-100"
        :label="__('Back')"
        :disabled="addAction.loading"
        @click="choosingFiles = false"
      />
      <ImageFilePicker v-model:picked="pickedFiles" :added="variant.images" />
    </div>
    <div v-show="!choosingFiles" class="space-y-6">
      <PriceFields
        v-if="!isGiftCard"
        ref="priceField"
        v-model:price="price"
        v-model:original-price="originalPrice"
        :price-error="isChanged ? priceError : ''"
        :original-price-error="isChanged ? originalError : ''"
        :price-description="priceHint"
      />

      <section v-if="sizes.length">
        <div class="flex items-center justify-between gap-2">
          <h4 class="text-base-semibold text-ink-gray-8">{{ __('Variants') }}</h4>
          <Button v-if="tracksStock" size="sm" icon-left="lucide-package-plus" :label="__('Add stock to all…')" @click="addStock(stockRows([variant]))" />
        </div>
        <table class="mt-2 w-full text-start">
          <thead>
            <tr class="border-b border-outline-gray-1 text-sm text-ink-gray-6">
              <th class="py-1.5 pe-3 ps-2 text-start font-normal">{{ rowOptionsLabel(product) || __('Variant') }}</th>
              <th v-if="tracksStock" class="py-1.5 pe-1.5 text-end font-normal">{{ __('In stock') }}</th>
              <th v-if="tracksStock" class="w-10 py-1.5"><span class="sr-only">{{ __('Add stock') }}</span></th>
            </tr>
          </thead>
          <tbody ref="sizeRows">
            <!-- The size Needs stock opened this for stays marked while the dialog is open. -->
            <tr
              v-for="size in sizes"
              :key="size.item_code"
              :data-size="size.item_code"
              class="border-b border-outline-gray-1 last:border-0"
              :class="{ 'bg-surface-gray-2': size.item_code === focusSize }"
            >
              <td class="py-1 pe-3 ps-2 text-base text-ink-gray-8">
                {{ size.size }}
              </td>
              <td v-if="tracksStock" class="py-1">
                <div class="flex justify-end">
                  <EditableStock
                    :size="size"
                    :title="sizeTitle(variant, size)"
                    @saved="emit('saved')"
                  />
                </div>
              </td>
              <td v-if="tracksStock" class="py-1 pe-1 text-end">
                <Button
                  data-add-stock
                  variant="ghost"
                  icon="lucide-package-plus"
                  :label="__('Add stock to {0}', [size.size])"
                  :tooltip="isMobile ? undefined : __('Add stock')"
                  @click="addStock(stockRows([{ ...variant, sizes: [size] }]))"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </section>

      <section>
        <h4 class="text-base-semibold text-ink-gray-8">{{ __('Photos') }}</h4>
        <p class="mt-1 text-p-sm text-ink-gray-6">{{ __('Photos save as you add them.') }}</p>
        <VariantMedia
          ref="variantMedia"
          class="mt-3"
          :variant="variant"
          in-dialog
          @saved="emit('saved')"
          @choose-files="choosingFiles = true"
        />
      </section>
    </div>
  </FormDialog>
</template>
