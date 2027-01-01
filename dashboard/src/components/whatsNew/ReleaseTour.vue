<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useDocumentVisibility, useEventListener, useMediaQuery, useRafFn } from '@vueuse/core'
import { Button, Progress } from 'frappe-ui'
import { isRtl, language } from '../../data/boot'
import { __ } from '../../data/translation'
import { dismissRelease, updates } from '../../ia/whatsNew'
import ReleasePreview from './ReleasePreview.vue'

defineProps({ footerTarget: { type: HTMLElement, default: null } })
defineEmits(['done'])

const tour = ref(null)
const previousButton = ref(null)
const nextButton = ref(null)
const stage = ref(null)
const caption = ref(null)
const index = ref(0)
const release = computed(() => updates[index.value])
const last = computed(() => index.value === updates.length - 1)
const reduced = useMediaQuery('(prefers-reduced-motion: reduce)')
const visible = useDocumentVisibility()
const paused = ref(reduced.value)
const playing = computed(() => !paused.value && visible.value === 'visible')
const progress = ref(0)
const video = ref(null)
const failed = ref(false)
// The recordings use English labels. Keep the translated previews in other languages.
const showClip = computed(() => release.value.video && !failed.value && (!release.value.demo || /^en(?:[-_]|$)/i.test(language)))
const still = computed(() => reduced.value || (paused.value && progress.value === 0))
const finished = computed(() => last.value && progress.value >= 1)
const playbackLabel = computed(() => {
  if (finished.value) return __('Replay updates')
  return paused.value ? __('Play updates') : __('Pause updates')
})

onMounted(dismissRelease)
watch(reduced, (value) => {
  if (value) paused.value = true
})

// Cancel an unfinished fade when someone skips ahead. Keyboard changes are immediate.
let animateChange = false
watch(index, (_, __, onCleanup) => {
  if (!animateChange || reduced.value) return
  const animations = [stage.value, caption.value].map((element) => element.animate(
    { opacity: [0, 1] },
    { duration: 150, easing: 'cubic-bezier(0.23, 1, 0.32, 1)' },
  ))
  onCleanup(() => animations.forEach((animation) => animation.cancel()))
}, { flush: 'post' })

function select(next, animate = true) {
  animateChange = animate
  // Previous disappears on the first slide. Keep keyboard focus with the navigation controls.
  if (next === 0 && previousButton.value?.$el === document.activeElement) nextButton.value.$el.focus()
  index.value = next
  progress.value = 0
  failed.value = false
  if (video.value?.readyState) video.value.currentTime = 0
}

function navigate(next, event) {
  if (next < 0 || next >= updates.length) return
  paused.value = true
  select(next, event.detail > 0)
}

useEventListener('keydown', (event) => {
  if (event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return
  if (!tour.value?.closest('[role="dialog"]')?.contains(event.target)) return
  event.preventDefault()
  navigate(index.value + ((event.key === 'ArrowRight') !== isRtl ? 1 : -1), event)
})

function segmentProgress(i) {
  if (i !== index.value) return i < index.value ? 100 : 0
  return 100 * progress.value
}

function advance() {
  if (last.value) {
    paused.value = true
    progress.value = 1
  } else select(index.value + 1)
}

function toggle(event) {
  if (finished.value) select(0, event.detail > 0)
  paused.value = !paused.value
}

// A recording owns its clock. Previews and stills give the reader ten seconds per release.
const timer = useRafFn(({ delta }) => {
  progress.value += Math.min(delta, 100) / 10000
  if (progress.value >= 1) advance()
}, { immediate: false, fpsLimit: 30 })

watch([playing, video], ([play, clip]) => {
  if (play && !clip) timer.resume()
  else timer.pause()
  if (!clip) return
  if (!play) clip.pause()
  else clip.play().catch((error) => {
    if (video.value !== clip || error.name === 'AbortError') return
    if (error.name === 'NotAllowedError') paused.value = true
    else failed.value = true
  })
}, { immediate: true, flush: 'post' })

function syncProgress({ target }) {
  if (target.duration) progress.value = target.currentTime / target.duration
}
</script>

<template>
  <div ref="tour" class="mx-auto max-w-xl">
    <div class="relative isolate grid h-[clamp(12.5rem,54vw,15rem)] sm:aspect-[2/1] sm:h-auto sm:min-h-56 w-full place-items-center overflow-hidden rounded-6 bg-surface-gray-2">
      <div ref="stage" class="absolute inset-0 grid place-items-center">
        <video
          v-if="showClip"
          :key="release.version"
          ref="video"
          class="absolute inset-0 size-full object-contain"
          :src="release.video"
          :poster="release.poster || release.image?.src"
          :aria-label="release.title"
          muted
          playsinline
          preload="metadata"
          @timeupdate="syncProgress"
          @ended="advance"
          @error="failed = true"
        />
        <ReleasePreview v-else :release="release" :progress="progress" :still="still" />
      </div>
    </div>
    <div class="mt-1 flex items-center gap-2 sm:mt-2">
      <Button
        class="-ms-2 min-w-[5.25rem] shrink-0 !justify-start touch-manipulation max-sm:h-11"
        variant="ghost"
        :label="finished ? __('Replay', null, 'Update tour') : paused ? __('Play') : __('Pause')"
        :icon-left="finished ? 'lucide-rotate-ccw' : paused ? 'lucide-play' : 'lucide-pause'"
        :aria-label="playbackLabel"
        @click="toggle"
      />
      <div class="flex min-w-0 flex-1 gap-1.5">
        <button
          v-for="(item, i) in updates"
          :key="item.version"
          type="button"
          class="group flex h-11 min-w-0 flex-1 touch-manipulation items-center rounded-4 sm:h-8 focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          :aria-current="i === index ? 'step' : undefined"
          :aria-label="item.title"
          @click="navigate(i, $event)"
        >
          <Progress
            aria-hidden="true"
            size="md"
            class="transition-transform duration-150 ease-out-strong can-hover:group-hover:scale-y-150 motion-reduce:transition-none [&_[role=progressbar]>div]:transition-none"
            :class="[
              i === index ? '[&_[role=progressbar]]:bg-surface-gray-5' : '[&_[role=progressbar]]:bg-surface-gray-3',
              { 'scale-y-150 [&_[role=progressbar]]:!bg-surface-gray-7': i === index && paused && !progress },
            ]"
            :value="segmentProgress(i)"
          />
        </button>
      </div>
      <span class="ms-1 text-sm tabular-nums text-ink-gray-6">{{ __('{0} of {1}', [index + 1, updates.length]) }}</span>
    </div>

    <div ref="caption" class="mt-2 grid" aria-live="polite" aria-atomic="true">
      <div
        v-for="(item, i) in updates"
        :key="item.version"
        :lang="item.language"
        :dir="item.direction"
        class="col-start-1 row-start-1"
        :class="{ invisible: index !== i }"
        :aria-hidden="index !== i"
      >
        <h3 class="text-balance text-2xl-semibold leading-snug text-ink-gray-9 sm:text-3xl-semibold">{{ item.title }}</h3>
        <p class="mt-1.5 text-p-base text-ink-gray-7">{{ item.summary }}</p>
      </div>
    </div>

    <Teleport :to="footerTarget" :disabled="!footerTarget">
      <div class="flex items-center gap-2" :class="{ 'mt-5': !footerTarget }">
        <a
          href="https://commera.app/changelog/"
          target="_blank"
          rel="noopener noreferrer"
          class="me-auto inline-flex touch-manipulation items-center max-sm:min-h-11 gap-1 text-base-medium text-ink-gray-7 can-hover:hover:text-ink-gray-9"
        >
          {{ __('Full changelog') }}
          <span class="lucide-arrow-up-right size-3.5" aria-hidden="true" />
        </a>
        <Button
          v-if="index > 0"
          ref="previousButton"
          class="touch-manipulation max-sm:size-11 rtl:-scale-x-100"
          icon="lucide-chevron-left"
          size="md"
          :aria-label="__('Previous')"
          @click="navigate(index - 1, $event)"
        />
        <Button
          ref="nextButton"
          class="min-w-20 touch-manipulation max-sm:h-11"
          size="md"
          variant="solid"
          :label="last ? __('Done') : __('Next')"
          :icon-right="last ? undefined : 'lucide-chevron-right rtl:-scale-x-100'"
          @click="last ? $emit('done') : navigate(index + 1, $event)"
        />
      </div>
    </Teleport>
  </div>
</template>
