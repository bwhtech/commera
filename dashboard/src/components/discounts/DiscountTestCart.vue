<script setup>
import { computed, ref } from 'vue'
import { Badge, Button, FormControl, Select, TextInput } from 'frappe-ui'
import { watchDebounced } from '@vueuse/core'
import TestCartPicker from './TestCartPicker.vue'
import { useAdminAction, wasAborted } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { discountMoney, moneyIn } from '../../data/format'

const props = defineProps({ discount: { type: Object, required: true } })

let nextLineId = 1
const newLine = () => ({ id: nextLineId++, item_code: null, qty: 1 })

const lines = ref([newLine()])
const paymentKind = ref('prepaid')
const shopper = ref('returning')
const customer = ref(null)
const result = ref(null)
const delivery = ref('')

const preview = useAdminAction('discounts.test_discount', { quiet: true })
const refusal = computed(() => (preview.error && !wasAborted(preview.error) ? errorMessage(preview.error) : null))

const codes = ref([])
const typedCode = ref('')
const codeError = ref('')
const applyAction = useAdminAction('discounts.test_discount', { quiet: true })
const codeStates = computed(() =>
  codes.value.map((code) => result.value?.codes?.find((state) => state.code === code) ?? { code }),
)

const money = (value) => moneyIn(value, result.value?.currency)

const QUANTITIES = [1, 2, 3, 4, 5].map((qty) => ({ label: String(qty), value: qty }))

const chosenLines = computed(() =>
  lines.value.filter((line) => line.item_code).map(({ item_code, qty }) => ({ item_code, qty })),
)

const cartWith = (cartCodes) => ({
  discount: props.discount,
  lines: chosenLines.value,
  ...(delivery.value === '' || delivery.value == null ? {} : { delivery: Number(delivery.value) }),
  payment_kind: paymentKind.value,
  first_order: shopper.value === 'new' ? 1 : 0,
  customer: customer.value,
  codes: cartCodes,
})

async function applyCode() {
  const code = typedCode.value.trim()
  if (!code || applyAction.loading) return
  codeError.value = ''
  try {
    const priced = await applyAction.submit(cartWith([...codes.value, code]))
    result.value = priced
    codes.value = priced.codes.map((state) => state.code)
    typedCode.value = ''
  } catch (error) {
    if (!wasAborted(error)) codeError.value = errorMessage(error)
  }
}

function removeCode(code) {
  codeError.value = ''
  codes.value = codes.value.filter((applied) => applied !== code)
}

watchDebounced(
  () => [props.discount, lines.value, paymentKind.value, shopper.value, customer.value, delivery.value, codes.value],
  async () => {
    if (!chosenLines.value.length) {
      result.value = null
      return
    }
    try {
      result.value = await preview.submit(cartWith(codes.value))
    } catch {
      if (refusal.value) result.value = null
    }
  },
  { debounce: 400, deep: true, immediate: true },
)
</script>

<template>
  <section class="rounded-5 border border-outline-gray-1 p-4">
    <h2 class="text-base-semibold text-ink-gray-8">{{ __('Test a cart') }}</h2>
    <p class="mt-0.5 text-p-sm text-ink-gray-5">{{ __('Priced the way checkout prices it, with this draft.') }}</p>

    <div class="mt-3 space-y-2">
      <!-- min-w-0: else a long name pushes the remove button out. -->
      <div v-for="(line, index) in lines" :key="line.id" class="grid grid-cols-[minmax(0,1fr)_4rem_auto] gap-1.5">
        <TestCartPicker
          v-model="line.item_code"
          class="min-w-0"
          target-type="Item"
          :placeholder="__('Search items')"
          :aria-label="__('Item on line {0}', [index + 1])"
        />
        <Select v-model="line.qty" :options="QUANTITIES" :aria-label="__('Quantity on line {0}', [index + 1])" />
        <Button icon="lucide-x" variant="ghost" :aria-label="__('Remove line {0}', [index + 1])" @click="lines.splice(index, 1)" />
      </div>
      <Button :label="__('Add item')" icon-left="lucide-plus" size="sm" @click="lines.push(newLine())" />
    </div>

    <div class="mt-3 grid grid-cols-[minmax(0,1fr)_auto] gap-1.5">
      <TestCartPicker v-model="customer" class="min-w-0" target-type="Customer" :placeholder="__('Any customer')" :aria-label="__('Customer')" />
      <Button v-if="customer" icon="lucide-x" variant="ghost" :aria-label="__('Clear customer')" @click="customer = null" />
    </div>

    <div class="mt-2 grid gap-2" :class="customer ? 'grid-cols-1' : 'grid-cols-2'">
      <Select
        v-model="paymentKind"
        :aria-label="__('Payment')"
        :options="[{ label: __('Prepaid'), value: 'prepaid' }, { label: __('Cash on delivery'), value: 'cod' }]"
      />
      <Select
        v-if="!customer"
        v-model="shopper"
        :aria-label="__('Shopper')"
        :options="[{ label: __('Returning shopper'), value: 'returning' }, { label: __('New shopper'), value: 'new' }]"
      />
    </div>

    <form v-if="chosenLines.length" class="mt-3" @submit.prevent="applyCode">
      <div class="flex items-end gap-1.5">
        <TextInput
          v-model="typedCode"
          class="min-w-0 flex-1"
          autocomplete="off"
          :label="__('Discount code')"
          @update:model-value="codeError = ''"
        />
        <Button type="submit" :label="__('Apply')" :disabled="!typedCode.trim()" :loading="applyAction.loading" />
      </div>
      <p v-if="codeError" role="alert" class="mt-1.5 text-p-sm text-ink-red-6">{{ codeError }}</p>
    </form>
    <ul v-if="chosenLines.length && codes.length" class="mt-2 space-y-1.5">
      <li v-for="state in codeStates" :key="state.code" class="rounded-4 bg-surface-gray-1 py-1.5 pe-1.5 ps-2.5">
        <div class="flex items-center gap-2">
          <bdi class="min-w-0 truncate text-sm-medium text-ink-gray-8">{{ state.code }}</bdi>
          <Badge v-if="state.applied" theme="green" :label="__('Applied')" />
          <Badge v-else-if="state.reason" theme="orange" :label="__('Not applied')" />
          <span v-if="state.applied" class="ms-auto shrink-0 text-p-sm tabular-nums text-ink-gray-7">{{ discountMoney(state.amount, money) }}</span>
          <Button
            :class="{ 'ms-auto': !state.applied }"
            size="sm"
            variant="ghost"
            :label="__('Remove')"
            :aria-label="__('Remove {0}', [state.code])"
            @click="removeCode(state.code)"
          />
        </div>
        <p v-if="state.reason" class="text-p-sm text-ink-amber-7">{{ state.reason }}</p>
      </li>
    </ul>

    <FormControl
      v-if="chosenLines.length"
      v-model="delivery"
      type="number"
      class="mt-3"
      min="0"
      step="any"
      :label="__('Delivery after discounts')"
      :placeholder="__('Enter a rate to estimate checkout')"
    />
    <p v-if="refusal" class="mt-4 flex items-start gap-1.5 border-t border-outline-gray-1 pt-3 text-p-sm text-ink-red-6">
      <span class="lucide-circle-alert mt-0.5 size-3.5 shrink-0" aria-hidden="true" />{{ refusal }}
    </p>
    <template v-else-if="result">
      <ul class="mt-4 space-y-1.5 border-t border-outline-gray-1 pt-3 text-p-sm">
        <li v-for="(line, index) in result.lines" :key="index" class="flex justify-between gap-3">
          <span class="min-w-0 truncate text-ink-gray-7">{{ line.title }} <span class="text-ink-gray-5">× {{ line.qty }}</span></span>
          <span class="shrink-0 text-end tabular-nums text-ink-gray-7">
            {{ money(line.price * line.qty) }}
            <span v-if="line.discount" class="block text-ink-gray-5">{{ discountMoney(line.discount, money) }}</span>
          </span>
        </li>
      </ul>
      <dl class="mt-3 space-y-1.5 border-t border-outline-gray-1 pt-3 text-p-sm">
        <div class="flex justify-between text-ink-gray-7"><dt>{{ __('Subtotal') }}</dt><dd class="tabular-nums">{{ money(result.subtotal) }}</dd></div>
        <div class="flex justify-between text-ink-gray-7">
          <dt>{{ __('Discount') }}</dt>
          <dd class="tabular-nums" :class="{ 'font-medium text-ink-gray-8': result.discount }">{{ discountMoney(result.discount, money) }}</dd>
        </div>
        <div class="flex justify-between text-base-medium text-ink-gray-8"><dt>{{ __('After discount') }}</dt><dd class="tabular-nums">{{ money(result.total) }}</dd></div>
        <template v-if="result.estimate && !preview.loading && delivery !== '' && Number(delivery) === result.estimate.delivery">
          <div class="flex justify-between"><dt>{{ __('Delivery') }}</dt><dd>{{ money(result.estimate.delivery) }}</dd></div>
          <div v-if="result.estimate.cod" class="flex justify-between"><dt>{{ __('COD fee') }}</dt><dd>{{ money(result.estimate.cod) }}</dd></div>
          <div v-if="result.estimate.tax" class="flex justify-between"><dt>{{ __('Other charges and tax') }}</dt><dd>{{ money(result.estimate.tax) }}</dd></div>
          <div v-if="result.estimate.rounding" class="flex justify-between"><dt>{{ __('Rounding') }}</dt><dd>{{ money(result.estimate.rounding) }}</dd></div>
          <div class="flex justify-between border-t border-outline-gray-2 pt-2 text-base-semibold tabular-nums">
            <dt>{{ __('Estimated checkout') }}</dt><dd>{{ money(result.estimate.payable) }}</dd>
          </div>
        </template>
      </dl>
      <p v-for="reason in result.reasons" :key="reason" class="mt-2 flex items-center gap-1.5 text-p-sm text-ink-amber-7">
        <span class="lucide-circle-alert size-3.5 shrink-0" aria-hidden="true" />{{ reason }}
      </p>
    </template>
  </section>
</template>
