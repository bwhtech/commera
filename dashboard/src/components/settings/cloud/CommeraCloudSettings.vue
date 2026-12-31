<script setup>
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { useTimeoutFn } from '@vueuse/core'
import { Alert, Button, SettingsBody, Skeleton, toast } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'
import CloudComingSoon from './CloudComingSoon.vue'
import CloudConnect from './CloudConnect.vue'
import CloudPlan from './CloudPlan.vue'
import CloudWelcome from './CloudWelcome.vue'
import { useInlineRead, useSettledError } from '../../../data/api'
import { SUPPORT_EMAIL, accessProblem } from '../../../data/cloudPlan'
import { canDisconnect, cloudActions, confirmDisconnect } from '../../../data/commeraCloud'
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
const problem = computed(() => accessProblem(plan.value?.access, connection.value?.team))
const isPlanLoading = computed(() => !connection.value || (isConnected.value && !plan.value && !planError.value))

// A fast answer comes before the loading card, and a slow one ends it at once.
const isLoading = computed(() => !connection.value && !connectionError.value)
const isSlow = ref(false)
const slowTimer = useTimeoutFn(() => (isSlow.value = true), 200, { immediate: false })
const isWaiting = computed(() => isLoading.value && isSlow.value)

const page = useTemplateRef('page')
let lastFocused = null
const isConnecting = ref(false)
const isRetrying = ref(false)
const connectError = ref('')
// The page slides back in from the sign-in, and does not fade: its button has the focus from the start.
const isReturn = ref(false)

// A store check that is still running answers later, and its answer needs the screen that asked.
onSettingsClose(() => {
  if (!cloudActions.loading.value) isConnecting.value = false
})

async function load() {
  connectError.value = ''
  await connectionRequest.reload()
  if (isConnected.value) await planRequest.reload()
}

// Read on each visit: an approval happens in Commera Cloud, and nothing tells the store about it.
watch(
  () => props.active,
  (isActive) => {
    slowTimer.stop()
    isSlow.value = false
    if (!isActive) {
      isReturn.value = false
      return
    }
    // From the first frame, because on a cold start the app itself is busy for longer than the wait.
    requestAnimationFrame(slowTimer.start)
    load()
  },
  { immediate: true },
)

// The button that opened a screen, or a dialog, is gone once it closes.
const focusPage = () =>
  nextTick(() => (page.value?.querySelector('[data-cloud-focus] button, [data-cloud-notice]') ?? page.value)?.focus())

function leaveConnect() {
  isConnecting.value = false
  focusPage()
}

function goBack() {
  isReturn.value = true
  leaveConnect()
}

async function connect() {
  if (!connection.value.on_frappe_cloud) {
    isConnecting.value = true
    return
  }
  // As in retry(): the button waits disabled, so the page holds the focus.
  page.value.focus({ preventScroll: true })
  isRetrying.value = true
  const { error } = await cloudActions.attempt('connect_frappe_cloud_store', {}, { quiet: true })
  if (!error) await onConnected()
  isRetrying.value = false
  if (!error) return
  connectError.value = errorMessage(error)
  await nextTick()
  if (document.activeElement.contains(page.value)) focusPage()
}

// The page is read before it shows, so the merchant lands on the plan and not on the old card.
async function onConnected() {
  await load()
  const isPending = plan.value?.access === 'pending'
  toast.success(isPending ? __('Store connected. Push notifications start once we approve it.') : __('Store connected to Commera Cloud'))
  leaveConnect()
}

// The button waits disabled, which drops the focus, so the page holds it until the answer is here.
// The answer brings a new Disconnect button. A merchant who went to the old one while waiting stays on it.
async function retry(reload) {
  page.value.focus({ preventScroll: true })
  await reload()
  await nextTick()
  // The dialog takes the focus of a button that is gone, so only a focus outside this chain is the merchant's.
  if (!document.activeElement.contains(page.value)) return
  const disconnect = lastFocused !== page.value && page.value?.querySelector('[data-cloud-disconnect]')
  if (disconnect) disconnect.focus()
  else focusPage()
}

async function onDisconnected() {
  isReturn.value = false
  await connectionRequest.reload()
  focusPage()
}

const supportAction = { label: __('Contact support'), href: `mailto:${SUPPORT_EMAIL}` }
const problemActions = computed(() => {
  const canReconnect = problem.value?.canReconnect && connection.value.can_manage
  const actions = [
    canReconnect && { label: __('Connect again'), loading: isRetrying.value, onClick: connect },
    problem.value?.hasSupport && supportAction,
    !problem.value?.canReconnect &&
      canDisconnect(connection.value) && { label: __('Disconnect'), onClick: () => confirmDisconnect(onDisconnected) },
  ]
  return actions.filter(Boolean)
})
</script>

<template>
  <CloudConnect v-if="isConnecting" :connection="connection" :on-connected="onConnected" @back="goBack" />

  <template v-else>
    <SettingsPanelHeader
      title="Commera Cloud"
      :description="__('Extra services for your store.')"
    />

    <SettingsBody v-scroll-fade>
      <div ref="page" class="flex flex-col gap-8 pt-1 outline-none" :class="{ 'is-return': isReturn }" role="region" aria-label="Commera Cloud" tabindex="-1" @focusin="lastFocused = $event.target">
        <p role="status" class="sr-only">{{ isWaiting ? __('Loading Commera Cloud…') : '' }}</p>
        <EmptyState
          v-if="connectionError && !connection"
          data-cloud-focus
          compact
          icon="lucide-triangle-alert"
          :title="__('This could not be loaded')"
          :description="__('Check your connection, then try again.')"
        >
          <Button class="max-sm:h-11" icon-left="lucide-refresh-cw" :label="__('Try again')" :loading="connectionRequest.loading" @click="retry(load)" />
        </EmptyState>
        <Alert
          v-else-if="connection?.status === 'off'"
          theme="gray"
          :title="__('Commera Cloud is off for this store')"
          :description="__('A site admin can turn it on in Commera Cloud Settings.')"
        />
        <CloudWelcome
          v-else-if="connection && !isConnected"
          :connection="connection"
          :error="connectError"
          :loading="isRetrying"
          :is-still="isReturn || !active"
          @connect="connect"
        />
        <Alert
          v-else-if="problem"
          data-cloud-focus
          theme="amber"
          class="cloud-arrive max-sm:[&_:is(a,button)]:h-11"
          :title="problem.title"
          :description="connectError || problem.description"
          :primary-action="problemActions[0]"
          :secondary-action="problemActions[1]"
        />
        <CloudPlan
          v-else-if="connection"
          :connection="connection"
          :plan="plan"
          :error="planError"
          :loading="planRequest.loading"
          @retry="retry(planRequest.reload)"
          @disconnected="onDisconnected"
        />
        <!-- It looks like no state in particular. -->
        <section v-else-if="isWaiting" class="cloud-arrive rounded-7 border border-outline-gray-2 p-5" aria-busy="true">
          <Skeleton class="h-4 w-40 rounded-4" />
          <Skeleton class="mt-2.5 h-4 w-full max-w-80 rounded-4" />
          <Skeleton class="mt-1.5 h-4 w-48 rounded-4" />
        </section>

        <!-- What stands above it is known only now, and it must not move after that: a new state gets a new section. -->
        <CloudComingSoon
          v-if="connection && !isPlanLoading"
          :key="`${connection.status} ${plan?.access}`"
          class="cloud-arrive"
          :plan="plan"
        />
      </div>
    </SettingsBody>
  </template>
</template>

<style scoped>
.is-return {
  transition: transform 200ms theme('transitionTimingFunction.out-strong');
}

.is-return :deep(.cloud-arrive) {
  transition: none;
}

@media (prefers-reduced-motion: no-preference) {
  @starting-style {
    .is-return {
      transform: translateX(-16px);
    }

    [dir='rtl'] .is-return {
      transform: translateX(16px);
    }
  }
}
</style>
