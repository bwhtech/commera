<script setup>
import { computed } from 'vue'
import { Progress } from 'frappe-ui'
import { longDate, moneyIn } from '../../data/format'
import { customerRoute, orderRoute } from '../../ia/routes'
import { __ } from '../../data/translation'

const props = defineProps({
  quote: { type: Object, required: true },
  draftTotal: { type: Number, required: true },
  hasTerms: { type: Boolean, default: true },
  stacked: { type: Boolean, default: false },
})

const hasCredit = computed(() => Number(props.quote.credit?.credit_limit) > 0)
const creditLimit = computed(() => Number(props.quote.credit?.credit_limit) || 0)
const outstanding = computed(() => Number(props.quote.credit?.outstanding) || 0)
const available = computed(() => Number(props.quote.credit?.available) || 0)

const creditShortfall = computed(() => {
  if (!hasCredit.value || !props.hasTerms || props.quote.credit?.bypass || props.quote.sales_order) return 0
  return Math.max(props.draftTotal - available.value, 0)
})

const creditUsedPercent = computed(() => {
  if (!creditLimit.value) return 0
  return Math.min(Math.round((outstanding.value / creditLimit.value) * 100), 100)
})

const projectedPercent = computed(() => {
  if (!creditLimit.value || props.quote.sales_order || !props.hasTerms) return null
  return Math.round(((outstanding.value + props.draftTotal) / creditLimit.value) * 100)
})
</script>

<template>
  <div
    class="divide-y divide-outline-gray-1"
    :class="{ 'sm:grid sm:grid-cols-2 sm:divide-x sm:divide-y-0': stacked }"
  >
    <div class="min-w-0 divide-y divide-outline-gray-1">
      <section class="px-4 py-4">
        <p class="text-sm text-ink-gray-6">{{ __('Buyer') }}</p>
        <router-link
          :to="customerRoute(quote.customer)"
          class="mt-1 inline-flex max-w-full items-center gap-1 text-base font-medium text-ink-gray-9 underline decoration-outline-gray-3 underline-offset-2 hover:decoration-ink-gray-8"
        >
          <span class="truncate">{{ quote.customer_name }}</span>
          <span class="lucide-arrow-right size-3.5 shrink-0 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
        </router-link>
        <p v-if="quote.contact_email" class="mt-0.5 truncate text-sm text-ink-gray-6">
          {{ quote.contact_email }}
        </p>
      </section>

      <section v-if="hasCredit" class="space-y-2.5 px-4 py-4">
        <div class="flex items-center justify-between gap-2">
          <p class="text-sm text-ink-gray-6">{{ __('Credit') }}</p>
          <span class="text-xs tabular-nums" :class="creditShortfall > 0 ? 'font-medium text-ink-red-7' : 'text-ink-gray-5'">
            <template v-if="projectedPercent != null">
              {{ __('{0}% → {1}% if accepted', [creditUsedPercent, projectedPercent]) }}
            </template>
            <template v-else>
              {{ __('{0}% used', [creditUsedPercent]) }}
            </template>
          </span>
        </div>
        <Progress
          size="lg"
          :value="Math.min(projectedPercent ?? creditUsedPercent, 100)"
          :class="creditShortfall > 0 ? '[&_[role=progressbar]>div]:bg-surface-red-6' : ''"
        />
        <dl class="space-y-1.5 text-sm">
          <div class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Credit limit') }}</dt>
            <dd class="text-ink-gray-8 tabular-nums">{{ moneyIn(creditLimit, quote.currency) }}</dd>
          </div>
          <div class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Outstanding') }}</dt>
            <dd class="text-ink-gray-8 tabular-nums">{{ moneyIn(outstanding, quote.currency) }}</dd>
          </div>
          <div class="flex justify-between gap-2">
            <dt class="text-ink-gray-6">{{ __('Available') }}</dt>
            <dd class="font-medium text-ink-gray-9 tabular-nums">
              {{ moneyIn(available, quote.currency) }}
            </dd>
          </div>
          <div v-if="creditShortfall > 0" class="flex justify-between gap-2 border-t border-outline-gray-1 pt-1.5">
            <dt class="font-medium text-ink-red-7">{{ __('Shortfall') }}</dt>
            <dd class="font-medium text-ink-red-7 tabular-nums">
              {{ moneyIn(creditShortfall, quote.currency) }}
            </dd>
          </div>
        </dl>
      </section>
    </div>

    <section class="min-w-0 space-y-2 px-4 py-4">
      <p class="text-sm text-ink-gray-6">{{ __('Request details') }}</p>
      <dl class="space-y-1.5 text-sm">
        <div class="flex justify-between gap-2">
          <dt class="text-ink-gray-6">{{ __('Requested on') }}</dt>
          <dd class="text-ink-gray-8 tabular-nums">{{ longDate(quote.date) }}</dd>
        </div>
        <div v-if="quote.po_no" class="flex justify-between gap-2">
          <dt class="text-ink-gray-6">{{ __('PO number') }}</dt>
          <dd class="text-ink-gray-8">{{ quote.po_no }}</dd>
        </div>
        <div v-if="quote.needed_by" class="flex justify-between gap-2">
          <dt class="text-ink-gray-6">{{ __('Needed by') }}</dt>
          <dd class="text-ink-gray-8 tabular-nums">{{ longDate(quote.needed_by) }}</dd>
        </div>
        <div v-if="quote.sales_order" class="flex justify-between gap-2">
          <dt class="text-ink-gray-6">{{ __('Sales order') }}</dt>
          <dd>
            <router-link :to="orderRoute(quote.sales_order)" class="font-medium text-ink-gray-9 underline decoration-outline-gray-3 underline-offset-2 hover:decoration-ink-gray-8">
              {{ quote.sales_order }}
            </router-link>
          </dd>
        </div>
      </dl>
    </section>
  </div>
</template>
