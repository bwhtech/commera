<script setup>
import { computed } from 'vue'
import { Button, SettingsBody, SettingsRow, Switch, TextInput } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { useSettingsTab } from '../../data/useSettingsTab'

const props = defineProps({
  // Opening the tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const { settings, save, values, commit } = useSettingsTab('checkout', () => props.active)

const enabled = computed(() => Boolean(values.value.allow_guest_checkout))
</script>

<template>
  <SettingsPanelHeader
    :title="__('Checkout', null, 'Storefront checkout')"
    :description="__('How shoppers check out.')"
  />

  <SettingsBody v-scroll-fade>
    <!-- A refused read must not read as "guest checkout is off". -->
    <EmptyState
      v-if="settings.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('Guest checkout may still be on. This panel just cannot say.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="settings.loading && !settings.data" :rows="2" />

    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow
        :title="__('Allow guest checkout')"
        :description="__('Off, and shoppers sign in with an emailed code before they pay. Past guest orders stay viewable.')"
      >
        <Switch
          size="sm"
          :model-value="enabled"
          :disabled="save.loading"
          @update:model-value="commit('allow_guest_checkout', $event ? 1 : 0, __('Guest checkout'))"
        />
      </SettingsRow>

      <SettingsRow
        v-if="enabled"
        :title="__('Order link shows full details for (days)')"
        :description="__('The emailed order link shows the address and payment for this long, then only status and tracking. 0 means always.')"
      >
        <TextInput
          :model-value="values.guest_order_link_days"
          class="w-full sm:w-40"
          type="number"
          min="0"
          :disabled="save.loading"
          @change="commit('guest_order_link_days', $event.target.value, __('Order link days'))"
        />
      </SettingsRow>
    </div>
  </SettingsBody>
</template>
