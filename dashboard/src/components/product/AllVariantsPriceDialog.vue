<script setup>
import { computed, ref, watch } from 'vue'
import { toast } from 'frappe-ui'
import FormDialog from '../FormDialog.vue'
import PriceFields from '../PriceFields.vue'
import { useAdminAction, trySubmit } from '../../data/api'
import { formatNameList, hasPrice, originalPriceError, sharedValues } from '../../data/product'
import { sharedPriceRates } from './productDetail'
import { colorLabel } from '../../data/variants'
import { __ } from '../../data/translation'

/** One price for every variant, saved at once like the prices in the Variants list beside it. */
const props = defineProps({ product: { type: Object, required: true } })
const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['saved'])

const shared = computed(() => sharedValues(props.product.variants.flatMap((variant) => variant.sizes)))
const varies = computed(() => shared.value.varies)

// The scope in words: how many variants, and the colors they come in.
const scope = computed(() => {
  const count = props.product.variants.reduce((sum, variant) => sum + variant.sizes.length, 0)
  const colors = formatNameList(props.product.variants.map(colorLabel))
  const base = __('Changes all {0} variants in {1}. Saves right away.', [count, colors])
  if (!varies.value.includes('originalPrice')) return base
  return `${base} ${__("Leave Price blank to keep each variant's current regular price.")}`
})

const price = ref(null)
const originalPrice = ref(null)
// PriceFields keeps whether its Sale price is revealed, so each opening starts it afresh.
const opening = ref(0)

watch(open, (isOpen) => {
  if (!isOpen) return
  price.value = shared.value.values.price
  originalPrice.value = shared.value.values.originalPrice
  opening.value += 1
})

const isChanged = computed(
  () => price.value !== shared.value.values.price || originalPrice.value !== shared.value.values.originalPrice,
)
const priceError = computed(() => (hasPrice(price.value) ? '' : __('Enter a price above zero.')))
const originalError = computed(() => originalPriceError({ price: price.value, originalPrice: originalPrice.value }))
const reason = computed(() => {
  if (!isChanged.value) return __('Nothing has changed yet.')
  return priceError.value || originalError.value
})

const saveAction = useAdminAction('catalog.save_all_variant_values')

async function save() {
  if (reason.value || saveAction.loading) return
  const rates = sharedPriceRates(
    { price: price.value, originalPrice: originalPrice.value },
    { originalPriceVaries: varies.value.includes('originalPrice') },
  )
  const saved = await trySubmit(saveAction, { item_template: props.product.id, ...rates })
  if (!saved) return
  open.value = false
  toast.success(__('Price updated for every variant'))
  emit('saved')
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    size="md"
    :title="__('Set one price for all variants')"
    :description="scope"
    :primary-label="__('Set price')"
    :primary-disabled="Boolean(reason)"
    :reason="reason"
    :loading="saveAction.loading"
    :dirty="isChanged"
    @submit="save"
  >
    <PriceFields
      :key="opening"
      v-model:price="price"
      v-model:original-price="originalPrice"
      :price-varies="varies.includes('price')"
      :original-price-varies="varies.includes('originalPrice')"
      :price-error="isChanged ? priceError : ''"
      :original-price-error="isChanged ? originalError : ''"
    />
  </FormDialog>
</template>
