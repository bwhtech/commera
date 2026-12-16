<script setup>
import { computed } from 'vue'
import { Button, SettingsBody, SettingsRow, Switch } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import SettingsLinkControl from './SettingsLinkControl.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { b2bEnabled } from '../../data/boot'
import { useSettingsTab } from '../../data/useSettingsTab'
import { __ } from '../../data/translation'

const props = defineProps({
  // Opening the tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const { settings, save, values, commit } = useSettingsTab('b2b', () => props.active)

const enabled = computed(() => Boolean(values.value.b2b_enabled))
const priceListField = { fieldname: 'b2b_default_price_list', options: 'Price List' }

// The sidebar and Customers read the boot flag, so they follow the switch without a reload.
async function toggleEnabled(value) {
  await commit('b2b_enabled', value ? 1 : 0, __('Wholesale'))
  b2bEnabled.value = Boolean(values.value.b2b_enabled)
}
</script>

<template>
  <SettingsPanelHeader
    :title="__('Wholesale')"
    :description="__('Approved business customers buy from the same store at wholesale prices.')"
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
        :description="__('Signed-in shoppers can apply from the storefront. You approve each one in Customers. Retail checkout stays open to everyone.')"
      >
        <Switch size="sm" :model-value="enabled" :disabled="save.loading" @update:model-value="toggleEnabled" />
      </SettingsRow>

      <template v-if="enabled">
        <SettingsRow
          :title="__('Default wholesale price list')"
          :description="__('Approved customers see these prices unless their account has its own list. A market in another currency stays on retail prices.')"
        >
          <SettingsLinkControl
            class="w-full sm:w-72"
            :field="priceListField"
            options-path="settings.get_link_options"
            :model-value="values.b2b_default_price_list || ''"
            :disabled="save.loading"
            :placeholder="__('Select price list')"
            @update:model-value="commit('b2b_default_price_list', $event || '', __('Default wholesale price list'))"
          />
        </SettingsRow>

        <SettingsRow
          :title="__('Require a PO number')"
          :description="__('When this is off, wholesale customers can still add a PO number at checkout. It appears on the order.')"
        >
          <Switch
            size="sm"
            :model-value="Boolean(values.b2b_require_po_number)"
            :disabled="save.loading"
            @update:model-value="commit('b2b_require_po_number', $event ? 1 : 0, __('PO number'))"
          />
        </SettingsRow>
      </template>
    </div>
  </SettingsBody>
</template>
