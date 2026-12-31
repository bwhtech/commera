<script setup>
import { computed, ref, watch } from 'vue'
import { Alert, SettingsBody, toast } from 'frappe-ui'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'
import SettingsSkeleton from '../SettingsSkeleton.vue'
import CloudComingSoon from './CloudComingSoon.vue'
import CloudConnect from './CloudConnect.vue'
import CloudConnection from './CloudConnection.vue'
import CloudPlan from './CloudPlan.vue'
import CloudWelcome from './CloudWelcome.vue'
import { useInlineRead, useSettledError } from '../../../data/api'
import { accessProblem } from '../../../data/cloudPlan'
import { cloudActions } from '../../../data/commeraCloud'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { onSettingsClose } from '../../../ia/settings'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const connectionRequest = useInlineRead('cloud.get_connection')
// Its own read, because Commera Cloud answers it: the rest of the screen does not wait.
const planRequest = useInlineRead('cloud.get_plan')
const connectionError = useSettledError(connectionRequest)
const planError = useSettledError(planRequest)

const connection = computed(() => connectionRequest.data)
const isConnected = computed(() => connection.value?.status === 'connected')
const plan = computed(() => (isConnected.value ? planRequest.data : null))
const problem = computed(() => accessProblem(plan.value?.access))

const isConnecting = ref(false)
const isRetrying = ref(false)
onSettingsClose(() => (isConnecting.value = false))

// Read on each visit: an approval happens in Commera Cloud, and nothing tells the store about it.
watch(
  () => props.active,
  (isActive) => isActive && connectionRequest.reload(),
  { immediate: true },
)
watch(connection, () => isConnected.value && planRequest.reload())

async function connect() {
  if (!connection.value.on_frappe_cloud) {
    isConnecting.value = true
    return
  }
  isRetrying.value = true
  const { error } = await cloudActions.attempt('connect_frappe_cloud_store')
  isRetrying.value = false
  if (!error) onConnected()
}

function onConnected() {
  isConnecting.value = false
  connectionRequest.reload()
  toast.success(__('Store connected to Commera Cloud'))
}

const problemAction = computed(() =>
  problem.value?.canReconnect && connection.value.can_manage
    ? { label: __('Connect again'), loading: isRetrying.value, onClick: connect }
    : undefined,
)
</script>

<template>
  <CloudConnect
    v-if="isConnecting"
    :connection="connection"
    @back="isConnecting = false"
    @connected="onConnected"
  />

  <template v-else>
    <SettingsPanelHeader
      title="Commera Cloud"
      :description="__('Hosted services for your store, such as push notifications.')"
    />

    <SettingsBody v-scroll-fade>
      <Alert
        v-if="connectionError && !connection"
        theme="red"
        :title="__('Could not load Commera Cloud')"
        :description="errorMessage(connectionError)"
        :primary-action="{ label: __('Try again'), loading: connectionRequest.loading, onClick: () => connectionRequest.reload() }"
      />
      <SettingsSkeleton v-else-if="!connection" :rows="4" />

      <div v-else class="flex flex-col gap-9 pt-1">
        <Alert
          v-if="connection.status === 'off'"
          theme="gray"
          :title="__('Commera Cloud is off for this store')"
          :description="__('A site admin turned it off in Commera Cloud Settings in Desk.')"
        />
        <CloudWelcome
          v-else-if="!isConnected"
          :connection="connection"
          :loading="isRetrying"
          @connect="connect"
        />
        <Alert
          v-else-if="problem"
          theme="amber"
          :title="problem.title"
          :description="problem.description"
          :primary-action="problemAction"
        />
        <CloudPlan
          v-else
          :plan="plan"
          :team="connection.team"
          :error="planError"
          :loading="planRequest.loading"
          @retry="planRequest.reload()"
        />

        <CloudComingSoon :has-plan-cards="Boolean(plan?.higher_plans?.length)" />

        <CloudConnection v-if="isConnected" :connection="connection" @disconnected="connectionRequest.reload()" />
      </div>
    </SettingsBody>
  </template>
</template>
