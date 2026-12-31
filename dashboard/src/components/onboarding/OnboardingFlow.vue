<script setup>
/**
 * First-run onboarding, covering the whole app until it is finished: one step at a time on the
 * right, the store building itself on the left. App.vue renders this instead of the shell.
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Button, Spinner } from 'frappe-ui'
import { bootValue, storeName } from '../../data/boot'
import { errorMessage } from '../../data/errors'
import {
  completeOnboarding,
  loadOnboarding,
  onboarding,
  onboardingLoadError,
  resumeSetupPolling,
  saveBrand,
  saveProfile,
  startStoreSetup,
  stopSetupPolling,
  storeSetup,
} from '../../data/onboarding'
import { __ } from '../../data/translation'
import { homeArrival } from '../../ia/homeTasks'
import {
  adoptRecord,
  closeOnboarding,
  currentStep,
  draft,
  flow,
  forgetOnboardingStep,
  goToStep,
  lookFor,
  readSavedStep,
} from '../../ia/onboarding'
import { normalizeGstin } from '../../ia/gstAddress'
import { STEP_INDEX, asksForGstin, canFinish, missingField, resumeStep, storePicks } from '../../ia/onboardingSteps'
import { useEntrance } from '../../utils/reveal'
import OnboardingPreview from './OnboardingPreview.vue'
import StepYou from './steps/StepYou.vue'
import StepStore from './steps/StepStore.vue'
import StepDone from './steps/StepDone.vue'

const STEP_COMPONENTS = {
  you: StepYou,
  store: StepStore,
  done: StepDone,
}

// One class per step, listed so Tailwind can see them. A transform, not a width, so the fill
// never touches layout; the first step shows a sliver rather than an empty track.
const PROGRESS = ['scale-x-[0.04]', 'scale-x-50', 'scale-x-100']

// Forward enters from the right and leaves to the left; Back plays the same path in reverse.
const SLIDES = {
  forward: { enter: 'translate-x-4 opacity-0 motion-reduce:translate-x-0', leave: '-translate-x-4 opacity-0 motion-reduce:translate-x-0' },
  back: { enter: '-translate-x-4 opacity-0 motion-reduce:translate-x-0', leave: 'translate-x-4 opacity-0 motion-reduce:translate-x-0' },
}

const router = useRouter()
const saving = ref(false)
const finishing = ref(false)
const build = ref(0)
const retrying = ref(false)
// The record's load, which "Try again" repeats: 'idle' | 'loading' | 'error' | 'ready'.
const loadStatus = ref('idle')

const record = computed(() => onboarding.value)
// The column mounts empty while the record loads, so its entrance waits for the record.
const entered = useEntrance(() => Boolean(record.value))
const step = computed(() => currentStep.value)
const slide = computed(() => (flow.direction > 0 ? SLIDES.forward : SLIDES.back))
const needsPassword = computed(() => Boolean(record.value?.needs_password))
const look = lookFor('Commera Standard')
const isReady = computed(() => canFinish(storeSetup.status))

const stepProps = computed(() => {
  if (step.value.key === 'you') return { needsPassword: needsPassword.value }
  if (step.value.key === 'store') return { record: record.value }
  if (step.value.key === 'done') {
    return { finishing: finishing.value, setupStatus: storeSetup.status, setupStage: storeSetup.stage, look }
  }
  return {}
})

const title = computed(() => {
  if (step.value.key === 'you') return draft.fullName ? __('Welcome, {0}', [draft.fullName.trim().split(' ')[0]]) : step.value.title
  return step.value.title
})

const submitLabel = computed(() => {
  if (step.value.key !== 'store') return __('Continue')
  return draft.existingStore ? __('Connect store') : __('Create store')
})

async function load() {
  // The read is one shared request: a second click would abort the first and send it again.
  if (loadStatus.value === 'loading') return
  loadStatus.value = 'loading'
  const data = await loadOnboarding()
  loadStatus.value = data ? 'ready' : 'error'
  if (!data) return
  adoptRecord(data)
  goToStep(resumeStep(readSavedStep(), storeSetup.status))
}

onMounted(load)

// The poll is module state and outlives this component: finishing (or a reload into the shell)
// must not leave it asking every few seconds behind Home.
onBeforeUnmount(stopSetupPolling)

const asksGstin = computed(() => asksForGstin(record.value, draft))

function gstValues() {
  if (!asksGstin.value || !draft.gstin.trim()) return {}
  return { gstin: normalizeGstin(draft.gstin), gst_address: { ...draft.gstAddress } }
}

function storeSetupValues() {
  if (draft.existingStore) {
    return {
      store_name: draft.storeName.trim(),
      store_category: draft.storeCategory,
      country: draft.country,
      currency: draft.currency,
      time_zone: draft.timeZone,
      company: draft.company,
      price_list: draft.priceList || undefined,
      warehouse: draft.warehouse || undefined,
      ...gstValues(),
    }
  }
  return {
    store_name: draft.storeName.trim(),
    store_category: draft.storeCategory,
    country: draft.country,
    currency: draft.currency,
    time_zone: draft.timeZone,
    chart_of_accounts: draft.chartOfAccounts,
    fiscal_year_start_month: draft.fiscalYearStartMonth || undefined,
    company_abbr: draft.companyAbbr.trim() || undefined,
    enable_telemetry: draft.shareUsageData ? 1 : 0,
    ...gstValues(),
  }
}

// What Continue writes before moving on. A step missing here has nothing of its own to save.
// The store step goes through startBuild instead.
const SAVES = {
  you: () => saveProfile(draft),
}

const missing = computed(() =>
  missingField(step.value.key, draft, {
    needsPassword: needsPassword.value,
    picks: storePicks(record.value?.existing_store, draft.company),
    asksGstin: asksGstin.value,
  }),
)

async function next() {
  if (missing.value) {
    flow.showErrors = true
    return
  }
  // Enter in a field submits the form even while the Continue button shows its spinner.
  if (saving.value) return
  if (step.value.key === 'store') return startBuild()
  saving.value = true
  const saved = await (SAVES[step.value.key]?.() ?? true)
  saving.value = false
  if (saved) goToStep(flow.index + 1)
}

// Only a refused setup goes back to the store step: once setup runs, a failed logo save
// (already toasted) must not send the merchant back to start a second setup.
async function startBuild() {
  saving.value = true
  goToStep(STEP_INDEX.done)
  try {
    if (!(await startStoreSetup(storeSetupValues()))) {
      goToStep(STEP_INDEX.store)
      return
    }
    await saveBrand(draft)
  } finally {
    saving.value = false
  }
}

async function retrySetup() {
  if (retrying.value) return
  retrying.value = true
  await startStoreSetup(storeSetupValues())
  retrying.value = false
}

async function finish() {
  if (!isReady.value || finishing.value) return
  finishing.value = true
  const completed = await completeOnboarding()
  if (!completed) {
    finishing.value = false
    return
  }
  homeArrival.entrance = 'onboarding'
  // format.js reads the boot's currency once at load. Setup may have changed it, and then every
  // money figure would wear the old symbol until a reload.
  if (bootValue('currency', '') !== draft.currency) {
    // Not closeOnboarding(): the shell would flash in with the stale boot before the reload lands.
    forgetOnboardingStep()
    window.location.assign('/commera/')
    return
  }
  storeName.value = draft.storeName.trim()
  // An add-product dialog closed during onboarding left the URL on that product.
  await router.replace('/')
  closeOnboarding()
}
</script>

<template>
  <div class="fixed inset-0 z-10 flex bg-surface-base" data-onboarding>
    <aside class="hidden min-w-0 flex-1 items-center justify-center bg-surface-gray-2 p-10 lg:flex">
      <OnboardingPreview :focus="step.focus" :stage="flow.index" :look="look" :build="step.key === 'done' ? build : null" />
    </aside>

    <main class="flex h-full w-full flex-col lg:w-[480px] lg:shrink-0 xl:w-[520px]">
      <!-- Back sits alone in the corner, as in Raven's setup; the badge only ever shares the row. -->
      <header class="flex h-14 shrink-0 items-center px-4">
        <Button
          v-if="flow.index > 0 && step.key !== 'done'"
          variant="ghost"
          size="md"
          icon-left="lucide-arrow-left rtl:-scale-x-100"
          :label="__('Back')"
          :disabled="saving"
          @click="goToStep(flow.index - 1)"
        />
        <div class="ms-auto" aria-live="polite">
          <Transition
            mode="out-in"
            enter-active-class="transition-[opacity,transform] duration-300 ease-out-strong"
            enter-from-class="scale-95 opacity-0 motion-reduce:scale-100"
            leave-active-class="transition-opacity duration-150"
            leave-to-class="opacity-0"
          >
            <span
              v-if="storeSetup.status === 'failed'"
              key="failed"
              class="flex items-center gap-1.5 text-sm text-ink-red-6"
              data-onboarding-setup="failed"
            >
              <span class="lucide-circle-alert size-3.5" aria-hidden="true" /> {{ __('Setup failed') }}
            </span>
          </Transition>
        </div>
      </header>

      <div v-if="!record" class="flex flex-1 items-center justify-center px-4">
        <div v-if="onboardingLoadError" class="max-w-sm space-y-3 text-center">
          <div class="space-y-1">
            <p class="text-base text-ink-gray-7">{{ __('Could not load your setup') }}</p>
            <p class="text-sm text-ink-gray-6">{{ errorMessage(onboardingLoadError) }}</p>
          </div>
          <Button :label="__('Try again')" :loading="loadStatus === 'loading'" @click="load" />
        </div>
        <Spinner v-else class="size-5 text-ink-gray-5" />
      </div>

      <div v-else class="mx-auto flex min-h-0 w-full max-w-sm flex-1 flex-col overflow-y-auto px-4 pb-10 pt-[10vh] sm:px-1">
        <div
          class="mb-8 h-[3px] shrink-0 overflow-hidden rounded-full bg-surface-gray-2 transition-[opacity,transform] delay-200 duration-500 ease-out-strong"
          :class="entered ? 'translate-y-0 opacity-100' : 'translate-y-2.5 opacity-0 motion-reduce:translate-y-0'"
        >
          <div
            class="h-full origin-left rounded-full rtl:origin-right bg-surface-gray-10 transition-transform duration-500 ease-in-out-strong"
            :class="PROGRESS[flow.index]"
          />
        </div>

        <Alert
          v-if="storeSetup.status === 'failed'"
          class="mb-6"
          theme="red"
          :title="storeSetup.error || __('Store setup failed')"
          :primary-action="{ label: __('Retry setup'), loading: retrying, onClick: retrySetup }"
        />
        <Alert
          v-else-if="storeSetup.status === 'running' && storeSetup.poll === 'stalled'"
          class="mb-6"
          theme="amber"
          :title="__('Setup is taking longer than usual')"
          :description="__('It may still finish. Check again in a minute, or reload the page.')"
          :primary-action="{ label: __('Check again'), onClick: resumeSetupPolling }"
        />

        <div
          class="relative flex flex-1 flex-col transition-[opacity,transform] delay-300 duration-500 ease-out-strong"
          :class="entered ? 'translate-y-0 opacity-100' : 'translate-y-2.5 opacity-0 motion-reduce:translate-y-0'"
        >
          <!-- Crossfade, not out-in, so Continue skips the exit wait. inset-0 keeps the leaving step's
               buttons pinned while it overlaps the new one. -->
          <Transition
            enter-active-class="transition-[opacity,transform] duration-300 ease-out-strong"
            :enter-from-class="slide.enter"
            leave-active-class="pointer-events-none absolute inset-0 transition-[opacity,transform] duration-150 ease-out-strong"
            :leave-to-class="slide.leave"
          >
            <form :key="step.key" novalidate class="flex flex-1 flex-col" :data-onboarding-step="step.key" @submit.prevent="next">
              <h1 v-if="step.key !== 'done'" class="mb-7 text-3xl-semibold text-ink-gray-9">{{ title }}</h1>

              <component :is="STEP_COMPONENTS[step.key]" v-bind="stepProps" @finish="finish" @build="build = $event" />

              <div v-if="step.key !== 'done'" class="mt-auto space-y-1 pt-8">
                <Button
                  type="submit"
                  variant="solid"
                  size="md"
                  :label="submitLabel"
                  class="w-full aria-disabled:!bg-surface-gray-2 aria-disabled:!text-ink-gray-4"
                  :aria-disabled="missing ? 'true' : undefined"
                  :loading="saving"
                />
                <Button v-if="step.optional" variant="ghost" size="md" :label="__('Skip')" class="w-full" :disabled="saving" @click="goToStep(flow.index + 1)" />
              </div>
            </form>
          </Transition>
        </div>
      </div>
    </main>
  </div>
</template>
