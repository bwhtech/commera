<script setup>
import { computed, ref } from 'vue'
import { Button, SettingsBody, SettingsRow, Switch } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsLinkControl from './SettingsLinkControl.vue'
import AskFlowButton from '../AskFlowButton.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { b2bEnabled, b2bQuotesEnabled, canUseFlow } from '../../data/boot'
import { useSettingsTab } from '../../data/useSettingsTab'
import { __ } from '../../data/translation'

const props = defineProps({
  // Opening the tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const { settings, values, commit } = useSettingsTab('b2b', () => props.active, {
  preserveEdits: true,
})
const WHOLESALE_PROMPT = __(
  'Set up wholesale pricing for my store. Use a price list for the wholesale price of each product, and pricing rules for lower prices on larger quantities. Ask me which products, prices and quantities to use, and show me the plan before you save anything.',
)
const savingFields = ref(new Set())

const enabled = computed(() => Boolean(values.value.b2b_enabled))
const priceListField = { fieldname: 'b2b_default_price_list', options: 'Price List' }
const isSaving = (field) => savingFields.value.has(field)

async function saveField(field, value, label) {
  savingFields.value = new Set([...savingFields.value, field])
  try {
    await commit(field, value, label)
  } finally {
    const next = new Set(savingFields.value)
    next.delete(field)
    savingFields.value = next
  }
}

// The sidebar and Customers read the boot flags, so they follow the switch without a reload.
async function toggleEnabled(value) {
  await saveField('b2b_enabled', value ? 1 : 0, __('Wholesale'))
  b2bEnabled.value = Boolean(values.value.b2b_enabled)
  b2bQuotesEnabled.value = Boolean(values.value.b2b_enabled && values.value.b2b_allow_quotes)
}

async function toggleQuotes(value) {
  await saveField('b2b_allow_quotes', value ? 1 : 0, __('Quote requests'))
  b2bQuotesEnabled.value = Boolean(values.value.b2b_enabled && values.value.b2b_allow_quotes)
}
</script>

<template>
  <SettingsPanelHeader
    :title="__('Wholesale')"
    :description="__('Sell to approved businesses at wholesale prices.')"
  />

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="settings.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('Try again to check whether wholesale is enabled.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="settings.loading && !settings.data" :rows="3" />

    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Enable wholesale')"
        :description="__('Shoppers apply on the storefront. Approve requests in Customers.')"
      >
        <Switch
          size="sm"
          :aria-label="__('Enable wholesale')"
          :model-value="enabled"
          :disabled="isSaving('b2b_enabled')"
          @update:model-value="toggleEnabled"
        />
      </SettingsRow>

      <Transition
        enter-active-class="transition duration-150 ease-out motion-reduce:transition-none"
        enter-from-class="opacity-0 -translate-y-1"
        leave-active-class="transition duration-100 ease-out motion-reduce:transition-none"
        leave-to-class="opacity-0 -translate-y-1"
      >
        <div v-if="enabled" class="divide-y divide-outline-gray-1">
          <SettingsRow
            :title="__('Default price list')"
            :description="__('Used unless a customer has their own list.')"
          >
            <SettingsLinkControl
              class="w-full sm:w-72 max-sm:[&_button]:h-10"
              :field="priceListField"
              options-path="settings.get_link_options"
              :model-value="values.b2b_default_price_list || ''"
              :disabled="isSaving('b2b_default_price_list')"
              :placeholder="__('Select price list')"
              @update:model-value="saveField('b2b_default_price_list', $event || '', __('Default price list'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Product prices')"
            :description="__('Set under Wholesale on each product.')"
          >
            <Button :label="__('Open products')" icon-right="lucide-arrow-right rtl:-scale-x-100" route="/products" />
          </SettingsRow>

          <SettingsRow
            v-if="canUseFlow"
            :title="__('Quantity discounts')"
            :description="__('Lower wholesale prices for larger orders.')"
          >
            <AskFlowButton :prompt="WHOLESALE_PROMPT" />
          </SettingsRow>

          <SettingsRow
            :title="__('Allow quote requests')"
            :description="__('Approved buyers can request custom pricing from cart.')"
          >
            <Switch
              size="sm"
              :aria-label="__('Allow quote requests')"
              :model-value="Boolean(values.b2b_allow_quotes)"
              :disabled="isSaving('b2b_allow_quotes')"
              @update:model-value="toggleQuotes"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Require PO number')"
            :description="__('Buyers must add a PO at checkout.')"
          >
            <Switch
              size="sm"
              :aria-label="__('Require PO number')"
              :model-value="Boolean(values.b2b_require_po_number)"
              :disabled="isSaving('b2b_require_po_number')"
              @update:model-value="saveField('b2b_require_po_number', $event ? 1 : 0, __('PO number'))"
            />
          </SettingsRow>
        </div>
      </Transition>
    </div>
  </SettingsBody>
</template>
