<script setup>
import { computed, ref, watch } from 'vue'
import { Button, FormControl, Skeleton, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import EditableValue from '../EditableValue.vue'
import FormDialog from '../FormDialog.vue'
import ProductSection from './ProductSection.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { moneyIn, priceRange, symbolFor } from '../../data/format'
import { hasPrice, sharedValues } from '../../data/product'
import { colorLabel, priceScopeHint } from '../../data/variants'
import { onSettingsClose, openSettings } from '../../ia/settings'
import { __ } from '../../data/translation'

const props = defineProps({ product: { type: Object, required: true } })

const prices = useAdminRead('b2b.get_product_prices', {
  params: () => ({ item_template: props.product.id }),
  refetch: true,
})
onSettingsClose(() => prices.reload())
watch(
  () => props.product.variants.flatMap((variant) => variant.sizes.map((size) => size.item_code)).join(),
  () => prices.reload(),
)

const currency = computed(() => prices.data?.currency ?? undefined)
const rows = computed(() =>
  props.product.variants
    .filter((variant) => variant.sizes.length)
    .map((variant) => {
      const rates = variant.sizes.map((size) => prices.data?.rates[size.item_code] ?? null)
      const retail = sharedValues(variant.sizes).values.price
      return {
        name: variant.name,
        variant,
        label: colorLabel(variant) || props.product.title,
        retail,
        rate: rates[0],
        varies: new Set(rates).size > 1,
        rangeLabel: rangeText(rates),
      }
    }),
)

function rangeText(rates) {
  const set = rates.filter(hasPrice)
  if (!set.length) return ''
  const low = Math.min(...set)
  const high = Math.max(...set)
  return low === high ? moneyIn(low, currency.value) : `${moneyIn(low, currency.value)} – ${moneyIn(high, currency.value)}`
}

const saveAction = useAdminAction('b2b.save_product_price', { quiet: true })

async function submitPrice(row, rate) {
  if (!hasPrice(rate)) return __('Enter a price above zero.')
  try {
    await saveAction.submit({ item_template: props.product.id, style_attribute_variant: row.name, rate })
  } catch (refusal) {
    return errorMessage(refusal)
  }
  toast.success(__('Wholesale price saved'))
  prices.reload()
  return ''
}

const allAction = useAdminAction('b2b.save_product_price')
const allOpen = ref(false)
const allRate = ref(null)
const allReason = computed(() => (hasPrice(allRate.value) ? '' : __('Enter a price above zero.')))

function openAll() {
  allRate.value = null
  allOpen.value = true
}

async function saveAll() {
  if (allReason.value || allAction.loading) return
  const saved = await trySubmit(allAction, { item_template: props.product.id, rate: Number(allRate.value) })
  if (!saved) return
  allOpen.value = false
  toast.success(__('Wholesale price saved'))
  prices.reload()
}

const COLUMNS = { base: ['minmax(0,1fr)', '8.5rem'], sm: ['minmax(0,1fr)', '7.5rem', '8.5rem'] }
</script>

<template>
  <ProductSection id="product-wholesale" :title="__('Wholesale')" :hint="prices.data?.price_list ? __('Price list: {0}', [prices.data.price_list]) : ''">
    <template v-if="prices.data?.price_list && rows.length > 1" #actions>
      <Button :label="__('Set one price for all variants')" icon-left="lucide-tag" @click="openAll" />
    </template>

    <div v-if="prices.error" class="flex flex-wrap items-center justify-between gap-3">
      <p class="text-p-base text-ink-gray-7">{{ __('This could not be loaded') }}</p>
      <Button :label="__('Try again')" @click="prices.reload()" />
    </div>
    <Skeleton v-else-if="!prices.data" class="h-8 rounded-4" />
    <div v-else-if="!prices.data.price_list" class="flex flex-wrap items-center justify-between gap-3">
      <p class="min-w-0 text-p-base text-ink-gray-7">
        {{
          prices.data.retail_price_list
            ? __('Shoppers also pay {0} prices. Wholesale needs a list of its own.', [prices.data.retail_price_list])
            : __('No price list is set for wholesale.')
        }}
      </p>
      <Button :label="__('Choose price list')" @click="openSettings('wholesale')" />
    </div>

    <List v-else class="list-row-px-2 -mx-2 -my-3" :columns="COLUMNS">
      <ListHeader class="text-ink-gray-6">
        <ListHeaderCell>{{ rows.length > 1 ? __('Variant') : __('Product') }}</ListHeaderCell>
        <ListHeaderCell class="justify-end max-sm:hidden">{{ __('Price') }}</ListHeaderCell>
        <ListHeaderCell class="justify-end pe-1.5">{{ __('Wholesale price') }}</ListHeaderCell>
      </ListHeader>
      <ListRows :items="rows" row-key="name" v-slot="{ item }">
        <ListRow class="min-h-11 py-1">
          <ListCell class="min-w-0">
            <span class="min-w-0">
              <span class="block truncate text-base-medium text-ink-gray-8">{{ item.label }}</span>
              <span class="block text-sm text-ink-gray-6 tabular-nums sm:hidden">{{ priceRange(item.retail, item.retail) }}</span>
            </span>
          </ListCell>
          <ListCell class="justify-end text-base text-ink-gray-6 tabular-nums max-sm:hidden">
            {{ priceRange(item.retail, item.retail) }}
          </ListCell>
          <ListCell class="justify-end">
            <EditableValue
              :model-value="item.varies ? null : item.rate"
              :label="__('Wholesale price')"
              :description="priceScopeHint(item.variant) || undefined"
              :trigger-label="__('Edit wholesale price of {0}', [item.label])"
              :submit="(rate) => submitPrice(item, rate)"
              :currency="currency"
              format="money"
              align="end"
            >
              <template #value>
                <span class="text-base" :class="{ 'text-ink-gray-6': !item.rangeLabel }">
                  {{ item.rangeLabel || __('No price') }}
                </span>
              </template>
            </EditableValue>
          </ListCell>
        </ListRow>
      </ListRows>
    </List>
  </ProductSection>

  <FormDialog
    v-model:open="allOpen"
    size="md"
    :title="__('Set one price for all variants')"
    :primary-label="__('Set price')"
    :primary-disabled="Boolean(allReason)"
    :reason="allReason"
    :loading="allAction.loading"
    :dirty="allRate != null && allRate !== ''"
    @submit="saveAll"
  >
    <FormControl v-model.number="allRate" type="number" inputmode="decimal" placeholder="0" :label="__('Wholesale price')">
      <template #prefix>
        <span class="text-base text-ink-gray-6">{{ symbolFor(currency) }}</span>
      </template>
    </FormControl>
  </FormDialog>
</template>
