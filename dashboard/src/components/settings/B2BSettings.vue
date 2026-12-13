<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Select, SettingsBody, SettingsRow, Switch, TextInput } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsLinkControl from './SettingsLinkControl.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { b2bEnabled } from '../../data/boot'
import { formatGroupedNumber, symbolFor } from '../../data/format'
import { useSettingsTab } from '../../data/useSettingsTab'
import { __ } from '../../data/translation'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const { settings, values, commit } = useSettingsTab('b2b', () => props.active)
const savingField = ref(null)
const minOrderFocused = ref(false)
const minOrderDraft = ref('')
const currencySymbol = symbolFor()

const enabled = computed(() => Boolean(values.value.b2b_enabled))
const allowQuotes = computed(() => Boolean(values.value.b2b_allow_quote_requests))
const allowInvoice = computed(() => Boolean(values.value.b2b_allow_invoice_checkout))
const storeModeOptions = [
  { label: __('Retail and wholesale'), value: 'Hybrid (D2C + B2B)' },
  { label: __('Wholesale only'), value: 'B2B Only' },
]

watch(enabled, (val) => {
  if (settings.data) b2bEnabled.value = val
})

watch(
  () => values.value.b2b_min_order_amount,
  (val) => {
    if (!minOrderFocused.value) {
      minOrderDraft.value = Number(val) > 0 ? formatGroupedNumber(val) : '0'
    }
  },
  { immediate: true },
)

const priceListField = { fieldname: 'b2b_default_price_list', options: 'Price List' }
const paymentTermsField = { fieldname: 'b2b_default_payment_terms', options: 'Payment Terms Template' }

async function commitField(field, value, label) {
  savingField.value = field
  try {
    await commit(field, value, label)
  } finally {
    savingField.value = null
  }
}

async function toggleEnabled(value) {
  await commitField('b2b_enabled', value ? 1 : 0, __('B2B mode'))
  b2bEnabled.value = Boolean(values.value.b2b_enabled)
}

function onMinOrderFocus() {
  minOrderFocused.value = true
  const raw = Number(values.value.b2b_min_order_amount) || 0
  minOrderDraft.value = raw > 0 ? String(raw) : ''
}

async function onMinOrderBlur() {
  minOrderFocused.value = false
  const numeric = Math.max(Number(String(minOrderDraft.value).replace(/,/g, '')) || 0, 0)
  minOrderDraft.value = numeric > 0 ? formatGroupedNumber(numeric) : '0'
  if (numeric !== (Number(values.value.b2b_min_order_amount) || 0)) {
    await commitField('b2b_min_order_amount', numeric, __('Minimum order amount'))
  }
}
</script>

<template>
  <SettingsPanelHeader :title="__('B2B & Wholesale')" />

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="settings.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('B2B settings could not be read right now.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="settings.loading && !settings.data" :rows="4" />

    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Enable B2B mode')"
        :description="__('Company accounts with wholesale price lists, quotes, and net payment terms.')"
      >
        <Switch
          size="sm"
          :model-value="enabled"
          :disabled="savingField === 'b2b_enabled'"
          @update:model-value="toggleEnabled"
        />
      </SettingsRow>

      <Transition
        enter-active-class="transition duration-200 ease-out motion-reduce:transition-opacity"
        enter-from-class="opacity-0 -translate-y-1 motion-reduce:translate-y-0"
        leave-active-class="transition duration-150 ease-in"
        leave-to-class="opacity-0"
      >
        <div v-if="enabled" class="divide-y divide-outline-gray-1 !border-t-0">
          <p class="pt-5 text-sm text-ink-gray-5 !border-t-0">{{ __('Access & approvals') }}</p>

          <SettingsRow
            class="!border-t-0"
            :title="__('Store mode')"
            :description="__('Serve retail and wholesale together, or restrict checkout to approved companies.')"
          >
            <Select
              class="w-full sm:w-52"
              :options="storeModeOptions"
              :model-value="values.b2b_store_mode || 'Hybrid (D2C + B2B)'"
              :disabled="savingField === 'b2b_store_mode'"
              @update:model-value="commitField('b2b_store_mode', $event, __('Store mode'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Hide prices until approved sign-in')"
            :description="__('Show a wholesale sign-in prompt instead of prices to guests and unapproved accounts.')"
          >
            <Switch
              size="sm"
              :model-value="Boolean(values.b2b_hide_prices_from_guests)"
              :disabled="savingField === 'b2b_hide_prices_from_guests'"
              @update:model-value="commitField('b2b_hide_prices_from_guests', $event ? 1 : 0, __('Price visibility'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Approve new accounts')"
            :description="__('Hold wholesale applications under Pending approval in Customers until you review them.')"
          >
            <Switch
              size="sm"
              :model-value="Boolean(values.b2b_require_account_approval)"
              :disabled="savingField === 'b2b_require_account_approval'"
              @update:model-value="commitField('b2b_require_account_approval', $event ? 1 : 0, __('Account approval'))"
            />
          </SettingsRow>

          <p class="pt-5 text-sm text-ink-gray-5 !border-t-0">{{ __('Quoting & ordering') }}</p>

          <SettingsRow
            class="!border-t-0"
            :title="__('Quote requests')"
            :description="__('Let buyers submit their cart for custom pricing before placing an order.')"
          >
            <Switch
              size="sm"
              :model-value="allowQuotes"
              :disabled="savingField === 'b2b_allow_quote_requests'"
              @update:model-value="commitField('b2b_allow_quote_requests', $event ? 1 : 0, __('Quote requests'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Minimum order amount')"
            :description="__('Minimum subtotal for direct checkout. Quotes stay open for any amount.')"
          >
            <TextInput
              v-model="minOrderDraft"
              class="w-full sm:w-40"
              type="text"
              inputmode="decimal"
              :disabled="savingField === 'b2b_min_order_amount'"
              @focus="onMinOrderFocus"
              @blur="onMinOrderBlur"
            >
              <template #prefix>
                <span class="text-base text-ink-gray-5">{{ currencySymbol }}</span>
              </template>
            </TextInput>
          </SettingsRow>

          <SettingsRow
            :title="__('Default wholesale price list')"
            :description="__('Used when a company does not have its own price list.')"
          >
            <SettingsLinkControl
              class="w-full sm:w-52"
              :field="priceListField"
              options-path="settings.get_link_options"
              :model-value="values.b2b_default_price_list || ''"
              :disabled="savingField === 'b2b_default_price_list'"
              :placeholder="__('Select price list')"
              @update:model-value="commitField('b2b_default_price_list', $event || '', __('Default wholesale price list'))"
            />
          </SettingsRow>

          <p class="pt-5 text-sm text-ink-gray-5 !border-t-0">{{ __('Invoicing & terms') }}</p>

          <SettingsRow
            class="!border-t-0"
            :title="__('Pay on invoice')"
            :description="__('Let approved companies order now and pay later on their payment terms.')"
          >
            <Switch
              size="sm"
              :model-value="allowInvoice"
              :disabled="savingField === 'b2b_allow_invoice_checkout'"
              @update:model-value="commitField('b2b_allow_invoice_checkout', $event ? 1 : 0, __('Pay on invoice'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Require PO number at checkout')"
            :description="__('Ask approved buyers for a Purchase Order number before placing an order.')"
          >
            <Switch
              size="sm"
              :model-value="Boolean(values.b2b_require_po_number)"
              :disabled="savingField === 'b2b_require_po_number'"
              @update:model-value="commitField('b2b_require_po_number', $event ? 1 : 0, __('PO number requirement'))"
            />
          </SettingsRow>

          <SettingsRow
            v-if="allowInvoice || allowQuotes"
            :title="__('Default payment terms')"
            :description="__('Fallback terms (such as Net 30) when a company has no terms of its own.')"
          >
            <SettingsLinkControl
              class="w-full sm:w-52"
              :field="paymentTermsField"
              options-path="settings.get_link_options"
              :model-value="values.b2b_default_payment_terms || ''"
              :disabled="savingField === 'b2b_default_payment_terms'"
              :placeholder="__('Select payment terms')"
              @update:model-value="commitField('b2b_default_payment_terms', $event || '', __('Default payment terms'))"
            />
          </SettingsRow>
        </div>
      </Transition>
    </div>
  </SettingsBody>
</template>
