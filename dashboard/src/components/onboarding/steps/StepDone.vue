<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Button } from 'frappe-ui'
import { draft } from '../../../ia/onboarding'
import { FINAL_BUILD, STEP_INDEX, buildDwell, setupBuildLevel } from '../../../ia/onboardingSteps'
import { __ } from '../../../data/translation'
import StoreCanvas from '../StoreCanvas.vue'

const props = defineProps({
  finishing: { type: Boolean, default: false },
  // The store setup's status: only `done` can finish, and a `failed` one is retried from the
  // alert above, so it must not read as a skeleton that will resolve on its own.
  setupStatus: { type: String, default: 'idle' },
  setupStage: { type: String, default: '' },
  look: { type: Object, required: true },
})
const emit = defineEmits(['finish', 'build'])

const CAPTIONS = [__('Creating your store'), __('Setting up your storefront'), __('Setting up store defaults'), __('Almost ready')]

const shownBuild = ref(0)
const isWelcome = ref(false)
const finishRequested = ref(false)
let beatTimer = null
let lastBeatAt = Date.now()

const reachedBuild = computed(() => setupBuildLevel(props.setupStatus, props.setupStage))
const isFailed = computed(() => props.setupStatus === 'failed')
const caption = computed(() => CAPTIONS[Math.min(shownBuild.value, CAPTIONS.length - 1)])
const storeName = computed(() => draft.storeName.trim())

// Re-armed whenever the setup moves, so a stage that lands during a paced hold plays at the shorter dwell.
function scheduleBeat() {
  clearTimeout(beatTimer)
  beatTimer = null
  const dwell = buildDwell(shownBuild.value, reachedBuild.value, isWelcome.value)
  if (dwell === null || isFailed.value) return
  beatTimer = setTimeout(beat, Math.max(0, dwell - (Date.now() - lastBeatAt)))
}

function beat() {
  beatTimer = null
  if (isFailed.value) return
  lastBeatAt = Date.now()
  if (isWelcome.value) {
    finishRequested.value = true
    emit('finish')
    return
  }
  if (shownBuild.value === FINAL_BUILD) isWelcome.value = true
  else shownBuild.value += 1
  scheduleBeat()
}

watch([reachedBuild, isFailed], scheduleBeat, { immediate: true })
watch(shownBuild, (level) => emit('build', level), { immediate: true })
onBeforeUnmount(() => clearTimeout(beatTimer))
</script>

<template>
  <div class="space-y-6" :data-onboarding-build="isWelcome ? 'welcome' : shownBuild">
    <div
      class="h-72 overflow-hidden rounded-5 border border-outline-gray-2 lg:hidden"
      :data-theme="look.dark ? 'dark' : undefined"
    >
      <StoreCanvas :stage="STEP_INDEX.done" :look="look" :build="shownBuild" mobile />
    </div>

    <Transition
      mode="out-in"
      enter-active-class="transition-[opacity,transform] duration-300 ease-out-strong"
      enter-from-class="translate-y-1 opacity-0 motion-reduce:translate-y-0"
      leave-active-class="transition-opacity duration-150"
      leave-to-class="opacity-0"
    >
      <div v-if="isWelcome" key="welcome">
        <h1 class="text-3xl-semibold text-ink-gray-9">{{ __('Welcome to Commera') }}</h1>
        <p v-if="storeName" class="mt-2 text-p-base text-ink-gray-6">{{ storeName }}</p>
      </div>
      <div v-else-if="isFailed" key="failed" aria-live="polite">
        <h1 class="text-3xl-semibold text-ink-red-6">{{ __('Store setup stopped') }}</h1>
        <p class="mt-2 text-p-base text-ink-gray-6">{{ __('Use Retry setup above to try again.') }}</p>
      </div>
      <p v-else :key="caption" class="text-3xl-semibold text-ink-gray-9" aria-live="polite">
        {{ caption }}
      </p>
    </Transition>

    <Button
      v-if="!isFailed && finishRequested && !finishing"
      variant="solid"
      size="md"
      class="w-full"
      :label="__('Go to Home')"
      @click="$emit('finish')"
    />
  </div>
</template>
