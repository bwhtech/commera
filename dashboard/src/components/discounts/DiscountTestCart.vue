<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { Badge, Button, LoadingText, Select, TextInput } from 'frappe-ui'
import { watchDebounced } from '@vueuse/core'
import NumberField from './NumberField.vue'
import OptionalFieldButton from './OptionalFieldButton.vue'
import Reveal from './Reveal.vue'
import TestCartPicker from './TestCartPicker.vue'
import { useAdminAction, wasAborted } from '../../data/api'
import { storeToday, toPayload } from '../../data/discounts'
import { errorMessage, isConnectionError } from '../../data/errors'
import { discountMoney, moneyIn, symbolFor } from '../../data/format'
import { revealInPage } from '../../utils/revealInPage'

const props = defineProps({ discount: { type: Object, required: true } })

let nextLineId = 1
const newLine = () => ({ id: nextLineId++, item_code: null, qty: 1 })

const open = ref(false)
const lines = ref([newLine()])
const paymentKind = ref('prepaid')
const shopper = ref('returning')
const customer = ref(null)
const result = ref(null)
const resultBox = ref(null)
const delivery = ref('')

const preview = useAdminAction('discounts.test_discount', { quiet: true })
const refusal = computed(() => (preview.error && !wasAborted(preview.error) ? errorMessage(preview.error) : null))

const canRetry = computed(() => isConnectionError(preview.error))

const codes = ref([])
const typedCode = ref('')
const codeError = ref('')
const showsOtherCode = ref(false)
const showsDelivery = ref(false)
const applyAction = useAdminAction('discounts.test_discount', { quiet: true })
// The code being edited is in the cart from the start: it is what the test is about.
const ownCode = computed(() => (props.discount.method === 'Code' ? props.discount.code?.trim().toUpperCase() || null : null))
// It can be taken out, to try one of the discount's unique codes in its place.
const usesOwnCode = ref(true)
watch(ownCode, () => (usesOwnCode.value = true))
const cartCodes = computed(() => [...new Set([usesOwnCode.value && ownCode.value, ...codes.value].filter(Boolean))])
// Another code can fill the cart while this discount is still waiting for its own.
const isLeftOut = computed(() => result.value?.includes_discount === false)
// A code not saved yet works only from the form, not from the cart's own code field.
const leftOutText = computed(() =>
  ownCode.value || props.discount.generated_codes
    ? __("This discount isn't in the cart. Add one of its codes to include it.")
    : __("This discount isn't in the cart. Fill in its Code in the form to include it."),
)
const codeStates = computed(() =>
  cartCodes.value.map((code) => result.value?.codes?.find((state) => state.code === code) ?? { code }),
)
// By the limits in the form, which Save may be about to change.
const isUsedUp = computed(() => {
  const { status, usage_limit: limit, performance } = props.discount
  if (!result.value) return status === 'Used Up'
  return result.value.budget_spent || Boolean(Number(limit) && performance?.orders >= Number(limit))
})
// The server prices the rules alone, so a discount shoppers can't use today still applies here.
const isUnavailable = computed(() => {
  const { enabled, starts_on: start, ends_on: end } = props.discount
  return !enabled || isUsedUp.value || start > storeToday() || Boolean(end && end < storeToday())
})
const unavailableText = computed(() =>
  isUsedUp.value && props.discount.status !== 'Used Up'
    ? __("Shoppers couldn't use it with these limits. This is what it would give.")
    : __("Shoppers can't use it today. This is what it would give."),
)

const symbol = computed(() => symbolFor(result.value?.currency || undefined))
const money = (value) => moneyIn(value, result.value?.currency)

const showsEstimate = computed(
  () => Boolean(result.value?.estimate) && delivery.value !== '' && Number(delivery.value) === result.value.estimate.delivery,
)

const chosenLines = computed(() =>
  lines.value.filter((line) => line.item_code).map(({ item_code, qty }) => ({ item_code, qty: Number(qty) })),
)
const hasWrongQuantity = (line) => Boolean(line.item_code) && !(Number.isInteger(Number(line.qty)) && Number(line.qty) > 0)
// Told once typing rests, so clearing the field to type another number is not called a mistake.
const showsWrongQuantity = ref(false)

const cartWith = (testedCodes) => ({
  // What Save would send: choices kept for another scope are not part of the rules.
  discount: toPayload(props.discount),
  lines: chosenLines.value,
  ...(delivery.value === '' || delivery.value == null ? {} : { delivery: Number(delivery.value) }),
  payment_kind: paymentKind.value,
  first_order: shopper.value === 'new' ? 1 : 0,
  customer: customer.value,
  codes: testedCodes,
})

// Each change to the cart outdates every price still on its way, so an answer lands only on its own cart.
let revision = 0
const isStale = ref(false)
const pricedInputs = () => [props.discount, lines.value, paymentKind.value, shopper.value, customer.value, delivery.value, cartCodes.value]
watch(
  pricedInputs,
  () => {
    revision += 1
    isStale.value = true
  },
  { deep: true, flush: 'sync' },
)

// A code taken away while its answer is on the way must not come back with it.
let codeRequest = 0

async function applyCode() {
  const code = typedCode.value.trim()
  if (!code || applyAction.loading) return
  codeError.value = ''
  const request = ++codeRequest
  const sent = cartCodes.value
  try {
    const { codes: priced } = await applyAction.submit(cartWith([...sent, code]))
    if (request !== codeRequest) return
    // The new code sends the cart to be priced again, with whatever else has changed since.
    const added = priced.map((state) => state.code).filter((applied) => !sent.includes(applied))
    codes.value = [...new Set([...codes.value, ...added])]
    typedCode.value = ''
  } catch (error) {
    if (request === codeRequest && !wasAborted(error)) codeError.value = errorMessage(error)
  }
}

function removeCode(code) {
  codeError.value = ''
  if (code === ownCode.value) usesOwnCode.value = false
  codes.value = codes.value.filter((applied) => applied !== code)
}

function removeOtherCodes() {
  codeRequest += 1
  codes.value = []
  typedCode.value = ''
  codeError.value = ''
}

async function price() {
  const priced = revision
  showsWrongQuantity.value = lines.value.some(hasWrongQuantity)
  if (!chosenLines.value.length || showsWrongQuantity.value) {
    result.value = null
    isStale.value = false
    return
  }
  try {
    const answer = await preview.submit(cartWith(cartCodes.value))
    if (priced !== revision) return
    const isFirst = !result.value
    result.value = answer
    if (isFirst) nextTick(() => revealInPage(resultBox.value))
  } catch {
    if (refusal.value && priced === revision) result.value = null
  } finally {
    if (priced === revision) isStale.value = false
  }
}

watchDebounced(pricedInputs, price, { debounce: 400, deep: true, immediate: true })
</script>

<template>
  <!-- Clipped: Reveal's room for focus rings would widen the rail, and its scroll fade would cover the edge. -->
  <section class="overflow-x-clip">
    <button
      type="button"
      class="flex w-full items-center gap-2 px-4 py-4 text-start focus-visible:-outline-offset-2 can-hover:hover:bg-surface-gray-1"
      :aria-expanded="open"
      @click="open = !open"
    >
      <span class="min-w-0 flex-1">
        <span class="block text-base-semibold text-ink-gray-8">{{ __('Test a cart') }}</span>
        <span class="mt-0.5 block text-p-sm text-ink-gray-6">{{ __('See what a shopper would pay.') }}</span>
      </span>
      <span
        class="lucide-chevron-down size-4 shrink-0 text-ink-gray-5 transition-transform duration-200 ease-out-strong motion-reduce:transition-none"
        :class="{ 'rotate-180': open }"
        aria-hidden="true"
      />
    </button>

    <Reveal :open="open">
      <div class="-mt-3 space-y-4 px-4 pb-4">
        <div class="space-y-2">
          <!-- min-w-0: else a long name pushes the remove button out. -->
          <div
            v-for="(line, index) in lines"
            :key="line.id"
            class="grid items-start gap-1.5"
            :class="lines.length > 1 ? 'grid-cols-[minmax(0,1fr)_3.5rem_auto]' : 'grid-cols-[minmax(0,1fr)_3.5rem]'"
          >
            <TestCartPicker
              v-model="line.item_code"
              class="min-w-0"
              target-type="Item"
              :placeholder="__('Search products')"
              :aria-label="__('Item on line {0}', [index + 1])"
            />
            <NumberField
              v-model="line.qty"
              whole
              class="[&_input[aria-invalid=true]]:border-outline-red-3 [&_input[aria-invalid=true]]:bg-surface-white"
              :aria-label="__('Quantity on line {0}', [index + 1])"
              :aria-invalid="(showsWrongQuantity && hasWrongQuantity(line)) || undefined"
              :aria-describedby="showsWrongQuantity && hasWrongQuantity(line) ? `test-cart-quantity-${line.id}` : undefined"
            />
            <Button
              v-if="lines.length > 1"
              class="touch-target"
              icon="lucide-x"
              variant="ghost"
              :aria-label="__('Remove line {0}', [index + 1])"
              @click="lines.splice(index, 1)"
            />
            <p
              v-if="showsWrongQuantity && hasWrongQuantity(line)"
              :id="`test-cart-quantity-${line.id}`"
              role="alert"
              class="col-span-full text-p-sm text-ink-red-7"
            >
              {{ __('Enter a whole quantity of 1 or more.') }}
            </p>
          </div>
          <Button class="touch-target -ms-2" :label="__('Add product')" icon-left="lucide-plus" size="sm" variant="ghost" @click="lines.push(newLine())" />
        </div>

        <!-- Right under the cart, so the price is in view as soon as a product is picked. -->
        <div
          v-if="chosenLines.length && !showsWrongQuantity"
          ref="resultBox"
          class="scroll-mb-24 space-y-3 rounded-4 bg-surface-gray-1 p-3 transition-opacity duration-150 motion-reduce:transition-none"
          :class="[isUnavailable ? 'min-h-44' : ownCode ? 'min-h-32' : 'min-h-24', { 'opacity-60': isStale && result }]"
          aria-live="polite"
          :aria-busy="isStale || undefined"
        >
          <div v-if="refusal" class="space-y-2">
            <p class="flex items-start gap-1.5 text-p-sm text-ink-red-7">
              <span class="lucide-circle-alert mt-0.5 size-3.5 shrink-0" aria-hidden="true" />{{ refusal }}
            </p>
            <Button v-if="canRetry" class="touch-target ms-5" size="sm" :label="__('Try again')" :loading="preview.loading" @click="price" />
          </div>
          <LoadingText v-else-if="!result" />
          <template v-else>
            <p v-if="isUnavailable" class="text-p-sm text-ink-gray-7">{{ unavailableText }}</p>
            <p v-if="isLeftOut" class="text-p-sm text-ink-gray-7">{{ leftOutText }}</p>
            <ul v-if="codeStates.length" class="space-y-2">
              <li v-for="state in codeStates" :key="state.code">
                <div class="flex min-h-6 items-center gap-2">
                  <bdi class="min-w-0 truncate text-sm-medium text-ink-gray-8">{{ state.code }}</bdi>
                  <Badge v-if="state.applied && isUnavailable && state.is_own" class="shrink-0" theme="gray" :label="__('Would apply')" />
                  <Badge v-else-if="state.applied" class="shrink-0" theme="green" :label="__('Applied')" />
                  <Badge v-else-if="state.reason" class="shrink-0" theme="amber" :label="__('Not applied')" />
                  <Button
                    class="touch-target -me-1.5 ms-auto"
                    size="sm"
                    icon="lucide-x"
                    variant="ghost"
                    :aria-label="__('Remove {0}', [state.code])"
                    @click="removeCode(state.code)"
                  />
                </div>
                <p v-if="state.reason" class="text-p-sm text-ink-gray-7">{{ state.reason }}</p>
              </li>
            </ul>
            <p v-for="reason in result.reasons" :key="reason" class="flex items-start gap-1.5 text-p-sm text-ink-gray-7">
              <span class="lucide-circle-alert mt-0.5 size-3.5 shrink-0" aria-hidden="true" />{{ reason }}
            </p>
            <p v-if="result.budget_limit != null" class="text-p-sm text-ink-gray-7">
              {{ __('Limited to the {0} left in the budget.', [money(result.budget_limit)]) }}
            </p>
            <ul v-if="result.lines.length > 1" class="space-y-1.5 text-p-sm">
              <li v-for="(line, index) in result.lines" :key="index" class="flex justify-between gap-3">
                <span class="flex min-w-0 text-ink-gray-7">
                  <span class="min-w-0 break-words">{{ line.title }}</span>
                  <span class="shrink-0 ps-1 text-ink-gray-6">× {{ line.qty }}</span>
                </span>
                <span class="shrink-0 text-end tabular-nums text-ink-gray-7">
                  {{ money(line.price * line.qty) }}
                  <span v-if="line.discount" class="block text-ink-gray-6">{{ discountMoney(line.discount, money) }}</span>
                </span>
              </li>
            </ul>
            <dl class="space-y-1.5 text-p-sm tabular-nums text-ink-gray-7">
              <div class="flex justify-between"><dt>{{ __('Subtotal') }}</dt><dd>{{ money(result.subtotal) }}</dd></div>
              <div class="flex justify-between">
                <dt>{{ __('Discount') }}</dt>
                <dd>{{ result.discount ? discountMoney(result.discount, money) : money(0) }}</dd>
              </div>
              <div class="flex justify-between text-base-medium text-ink-gray-8"><dt>{{ __('After discount') }}</dt><dd>{{ money(result.total) }}</dd></div>
              <template v-if="showsEstimate">
                <div class="flex justify-between"><dt>{{ __('Delivery') }}</dt><dd>{{ money(result.estimate.delivery) }}</dd></div>
                <div v-if="result.estimate.cod" class="flex justify-between"><dt>{{ __('COD fee') }}</dt><dd>{{ money(result.estimate.cod) }}</dd></div>
                <div v-if="result.estimate.tax" class="flex justify-between"><dt>{{ __('Other charges and tax') }}</dt><dd>{{ money(result.estimate.tax) }}</dd></div>
                <div v-if="result.estimate.rounding" class="flex justify-between"><dt>{{ __('Rounding') }}</dt><dd>{{ money(result.estimate.rounding) }}</dd></div>
                <div class="flex justify-between border-t border-outline-gray-2 pt-2 text-base-semibold text-ink-gray-8">
                  <dt>{{ __('Estimated checkout') }}</dt><dd>{{ money(result.estimate.payable) }}</dd>
                </div>
              </template>
            </dl>
          </template>
        </div>

        <div class="flex items-start gap-1.5">
          <TestCartPicker v-model="customer" class="min-w-0 flex-1" target-type="Customer" :label="__('Customer')" :placeholder="__('Any customer')" />
          <Button v-if="customer" class="touch-target mt-[1.375rem]" icon="lucide-x" variant="ghost" :aria-label="__('Clear customer')" @click="customer = null" />
        </div>
        <div class="grid gap-2" :class="{ 'grid-cols-2': !customer }">
          <Select
            v-if="!customer"
            v-model="shopper"
            :label="__('Shopper')"
            :options="[{ label: __('Returning'), value: 'returning' }, { label: __('New'), value: 'new' }]"
          />
          <Select
            v-model="paymentKind"
            :label="__('Payment')"
            :options="[{ label: __('Prepaid'), value: 'prepaid' }, { label: __('Cash on delivery'), value: 'cod' }]"
          />
        </div>

        <template v-if="chosenLines.length">
          <Reveal :open="showsOtherCode" focus>
            <form @submit.prevent="applyCode">
              <div class="flex items-end gap-1.5">
                <TextInput
                  v-model="typedCode"
                  class="min-w-0 flex-1 [&_input]:uppercase"
                  autocapitalize="characters"
                  autocomplete="off"
                  spellcheck="false"
                  :label="ownCode ? __('Other discount code') : __('Discount code')"
                  @update:model-value="codeError = ''"
                />
                <Button type="submit" :label="__('Apply')" :disabled="!typedCode.trim()" :loading="applyAction.loading" />
              </div>
              <p v-if="codeError" role="alert" class="mt-1.5 text-p-sm text-ink-red-7">{{ codeError }}</p>
            </form>
          </Reveal>
          <Reveal :open="showsDelivery" focus>
            <TextInput v-model="delivery" type="number" min="0" step="any" inputmode="decimal" :label="__('Delivery after discounts')">
              <template #prefix><span class="text-sm text-ink-gray-6">{{ symbol }}</span></template>
            </TextInput>
          </Reveal>
          <div class="!mt-2 flex flex-wrap gap-x-4">
            <OptionalFieldButton
              v-model:open="showsOtherCode"
              class="!me-0 -ms-2"
              :add-label="ownCode ? __('Add another code') : __('Add a code')"
              :remove-label="__('Remove code')"
              @remove="removeOtherCodes"
            />
            <OptionalFieldButton
              v-model:open="showsDelivery"
              class="!me-0 -ms-2"
              :add-label="__('Add delivery charge')"
              :remove-label="__('Remove delivery charge')"
              @remove="delivery = ''"
            />
          </div>
        </template>
      </div>
    </Reveal>
  </section>
</template>
