<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Badge, Button, Select, SettingsBody, SettingsRow, Switch, TextInput, toast } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import {
  abandonedCheckoutActions,
  RECOVERY_AUDIENCE_OPTIONS,
  RECOVERY_DELAY_OPTIONS,
} from '../../data/abandonedCheckouts'
import { useAdminRead } from '../../data/api'
import { pendingCustomerEmail } from '../../data/customerEmails'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { useSettingsTab } from '../../data/useSettingsTab'
import { settings as settingsDialog } from '../../ia/settings'

const props = defineProps({
  // Opening the tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const router = useRouter()
const { settings, save, values, commit } = useSettingsTab('checkout', () => props.active)
const recoveryRequest = useAdminRead('abandoned_checkouts.get_recovery_settings', { immediate: false })
const recovery = ref(null)
const savingRecovery = ref(false)

watch(
  () => props.active,
  (isActive) => {
    if (isActive && !recoveryRequest.loading) recoveryRequest.reload()
  },
  { immediate: true },
)

watch(
  () => recoveryRequest.data,
  (data) => {
    if (data) recovery.value = data
  },
  { immediate: true },
)

const enabled = computed(() => Boolean(values.value.allow_guest_checkout))
const recoveryEnabled = computed(() => Boolean(recovery.value?.enabled))
const recoveryDelay = computed(() => String(recovery.value?.delay_hours ?? 10))
const recoveryAudience = computed(() => recovery.value?.audience ?? 'Email Subscribers')

async function updateRecovery(patch, successMessage) {
  savingRecovery.value = true
  const updated = await abandonedCheckoutActions.call('save_recovery_settings', patch)
  savingRecovery.value = false
  if (!updated) return
  recovery.value = updated
  toast.success(successMessage)
}

function openEmailTemplate() {
  pendingCustomerEmail.value = 'abandoned_checkout'
  settingsDialog.tab = 'emails'
}

function openWorkflowEditor() {
  if (!recovery.value?.flow_name) return
  router.push({
    name: 'AutomationEditor',
    params: { id: recovery.value.flow_name },
    query: { from: 'checkout' },
  })
}
</script>

<template>
  <SettingsPanelHeader
    :title="__('Checkout', null, 'Storefront checkout')"
    :description="__('How shoppers check out and return items.')"
  />

  <SettingsBody v-scroll-fade>
    <!-- A refused read must not read as "guest checkout is off". -->
    <EmptyState
      v-if="settings.error"
      compact
      icon="lucide-triangle-alert"
      :title="__('Checkout settings could not be loaded')"
      :description="errorMessage(settings.error, __('Your saved checkout settings are still active. Try again.'))"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="settings.loading" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="settings.loading && !settings.data" :rows="4" />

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

      <SettingsRow
        :title="__('Return window (days)')"
        :description="__('Each package can be returned for this many days after its delivery date, in your store time zone. The last day is included. 0 turns off online returns.')"
      >
        <TextInput
          :model-value="values.return_period"
          class="w-full sm:w-40"
          type="number"
          min="0"
          :aria-label="__('Return window (days)')"
          :disabled="save.loading"
          @change="commit('return_period', $event.target.value, __('Return window'))"
        />
      </SettingsRow>

      <div v-if="recovery" class="divide-y divide-outline-gray-1 pt-5">
        <div class="pb-2">
          <div class="flex items-center gap-2">
            <h3 class="text-base font-medium text-ink-gray-8">{{ __('Abandoned checkout emails') }}</h3>
            <Badge
              v-if="recovery.is_customized"
              :label="__('Customized flow')"
              theme="gray"
              variant="subtle"
            />
          </div>
          <p class="mt-1 text-sm text-ink-gray-5">
            {{ __('Automatically email shoppers who leave checkout after entering their email address.') }}
          </p>
        </div>

        <div v-if="recovery.disabled_reason" class="py-3">
          <Alert
            theme="red"
            variant="subtle"
            :title="__('Recovery automation paused')"
            :description="recovery.disabled_reason"
            :primary-action="recovery.flow_name ? { label: __('Review workflow'), onClick: openWorkflowEditor } : undefined"
          />
        </div>

        <SettingsRow
          :title="__('Send abandoned checkout emails')"
          :description="__('Powered by a Frappe Automation Flow that waits for an order before emailing the shopper.')"
        >
          <Switch
            size="sm"
            :model-value="recoveryEnabled"
            :disabled="savingRecovery"
            @update:model-value="
              updateRecovery(
                { enabled: $event },
                $event ? __('Abandoned checkout emails are on') : __('Abandoned checkout emails are off'),
              )
            "
          />
        </SettingsRow>

        <template v-if="recoveryEnabled && !recovery.is_customized">
          <SettingsRow
            :title="__('Send to')"
            :description="__('Choose whether to email only marketing subscribers or anyone who enters an email at checkout.')"
          >
            <Select
              class="w-full sm:w-56 max-sm:h-10"
              :model-value="recoveryAudience"
              :options="RECOVERY_AUDIENCE_OPTIONS"
              :disabled="savingRecovery"
              @update:model-value="updateRecovery({ audience: $event }, __('Recovery audience saved'))"
            />
          </SettingsRow>

          <SettingsRow
            :title="__('Send after')"
            :description="__('Wait this long after checkout is abandoned before sending the reminder.')"
          >
            <Select
              class="w-full sm:w-56 max-sm:h-10"
              :model-value="recoveryDelay"
              :options="RECOVERY_DELAY_OPTIONS"
              :disabled="savingRecovery"
              @update:model-value="updateRecovery({ delay_hours: Number($event) }, __('Recovery delay saved'))"
            />
          </SettingsRow>
        </template>

        <SettingsRow
          v-if="recovery.flow_name"
          :title="recovery.is_customized ? __('Custom workflow') : __('Workflow')"
          :description="
            recovery.is_customized
              ? __('Timing and audience are managed directly on the customized automation flow.')
              : __('Inspect steps, run a test, or add follow-up actions in the visual automation builder.')
          "
        >
          <Button
            icon-left="lucide-workflow"
            variant="subtle"
            theme="gray"
            :label="__('Edit workflow')"
            @click="openWorkflowEditor"
          />
        </SettingsRow>

        <SettingsRow
          :title="__('Email design')"
          :description="__('Preview the abandoned checkout email, send yourself a test, or pick a custom Email Template.')"
        >
          <Button
            variant="subtle"
            theme="gray"
            :label="__('Customize email')"
            @click="openEmailTemplate"
          />
        </SettingsRow>
      </div>

      <div v-else-if="recoveryRequest.error" class="pt-5">
        <EmptyState
          compact
          icon="lucide-triangle-alert"
          :title="__('Abandoned checkout email settings could not be loaded')"
          :description="errorMessage(recoveryRequest.error)"
        >
          <Button
            :label="__('Try again')"
            variant="subtle"
            theme="gray"
            :loading="recoveryRequest.loading"
            @click="recoveryRequest.reload()"
          />
        </EmptyState>
      </div>
    </div>
  </SettingsBody>
</template>
