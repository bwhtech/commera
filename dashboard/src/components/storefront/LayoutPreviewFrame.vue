<script setup>
import { computed, onBeforeUnmount, onMounted, ref, useId, watch } from 'vue'
import { useEventListener } from '@vueuse/core'
import { Button, Skeleton, useColorScheme } from 'frappe-ui'
import { SECTION_GROUPS } from '../../data/themeLayout'
import { __ } from '../../data/translation'

const props = defineProps({
  editor: { type: Object, required: true },
})

const emit = defineEmits(['scroll'])

const { state, selectFromPreview } = props.editor

const frameId = useId()
const FRAME_NAMES = [`commera-theme-editor-preview-${frameId}-0`, `commera-theme-editor-preview-${frameId}-1`]
const MAX_SCROLL_WAIT_FRAMES = 10
const RENDERING_DELAY_MS = 150
const READY_GRACE_MS = 500
// A render whose frame never loads (a hung request, a dropped connection) fires neither `load`
// nor `preview-ready`, so nothing else would ever lift the overlay off the old preview.
const RENDER_TIMEOUT_MS = 30000

const frames = []
const form = ref(null)
const csrfInput = ref(null)
const visibleIndex = ref(null)
const rendering = ref(false)
let latestRender = 0
let readyRender = 0
// The render actually on screen. A frame can post ready and then hang on its load event.
let shownRender = 0
let stopLoadWait = null
const failed = ref(false)
let lastPosted = null
let renderingTimer = null
let renderTimeout = null
let unmounted = false

const action = computed(() => {
  const params = new URLSearchParams({ theme: state.theme, page: state.page, lang: state.language })
  if (state.previewEntry !== null) params.set('entry', state.previewEntry)
  return `/theme_editor_preview?${params}`
})

const visibleWindow = () => frames[visibleIndex.value]?.contentWindow

function post(type, data = {}, target = visibleWindow()) {
  target?.postMessage({ type, ...data }, window.location.origin)
}

function highlightTarget() {
  const selection = state.selection
  if (selection?.kind === 'section') {
    return { group: selection.group, id: selection.section, section: selection.section }
  }
  if (selection?.kind === 'block') return { group: selection.group, id: selection.block, section: selection.section }
  return { group: null, id: null, section: null }
}

function highlight(scroll, target) {
  const color = getComputedStyle(document.documentElement).getPropertyValue('--outline-blue-6').trim()
  post('commera:highlight', { ...highlightTarget(), color, scroll }, target)
}

function render() {
  if (!form.value || !state.loaded) return
  const layouts = state.parts.map((part) => [
    SECTION_GROUPS.includes(part.group) ? `${part.group}_layout` : 'layout',
    JSON.stringify(part.layout),
  ])
  const posted = JSON.stringify([action.value, state.settingsRevision, layouts])
  if (posted === lastPosted) return
  lastPosted = posted
  latestRender += 1
  const hiddenIndex = visibleIndex.value === 0 ? 1 : 0
  form.value.target = FRAME_NAMES[hiddenIndex]
  form.value.action = `${action.value}&render=${latestRender}`
  for (const input of form.value.querySelectorAll('input[data-part]')) input.remove()
  for (const [name, value] of layouts) {
    const input = document.createElement('input')
    input.type = 'hidden'
    input.dataset.part = name
    input.name = name
    input.value = value
    form.value.appendChild(input)
  }
  csrfInput.value.value = window.csrf_token ?? ''
  form.value.submit()
  clearTimeout(renderingTimer)
  renderingTimer = setTimeout(() => (rendering.value = true), RENDERING_DELAY_MS)
  const renderNumber = latestRender
  clearTimeout(renderTimeout)
  renderTimeout = setTimeout(() => {
    if (unmounted || renderNumber !== latestRender || shownRender === renderNumber) return
    renderFailed()
  }, RENDER_TIMEOUT_MS)
}

// The old preview stays; forgetting what was posted lets the next edit render again.
function renderFailed() {
  stopLoadWait?.()
  clearTimeout(renderingTimer)
  clearTimeout(renderTimeout)
  rendering.value = false
  lastPosted = null
  failed.value = true
}

const renderNumberOf = (index) => Number(new URLSearchParams(frames[index].contentWindow.location.search).get('render'))

async function onFrameLoad(index) {
  await new Promise((resolve) => setTimeout(resolve, READY_GRACE_MS))
  if (unmounted || index === visibleIndex.value || renderNumberOf(index) !== latestRender || readyRender === latestRender) return
  renderFailed()
}

const nextFrame = () => new Promise((resolve) => requestAnimationFrame(resolve))

async function swapIn(index, renderNumber) {
  const target = frames[index].contentWindow
  if (target.document.readyState !== 'complete') {
    const loaded = await new Promise((resolve) => {
      const finish = (value) => {
        target.removeEventListener('load', onLoad)
        stopLoadWait = null
        resolve(value)
      }
      const onLoad = () => finish(true)
      stopLoadWait = () => finish(false)
      target.addEventListener('load', onLoad)
    })
    if (!loaded) return
  }
  if (renderNumber !== latestRender) return
  const scrollY = visibleWindow()?.scrollY ?? 0
  post('commera:scroll-to', { y: scrollY }, target)
  highlight(false, target)
  for (let count = 0; count < MAX_SCROLL_WAIT_FRAMES && Math.abs(target.scrollY - scrollY) > 1; count += 1) {
    await nextFrame()
  }
  if (renderNumber !== latestRender) return
  failed.value = false
  visibleIndex.value = index
  shownRender = renderNumber
  clearTimeout(renderingTimer)
  clearTimeout(renderTimeout)
  rendering.value = false
}

useEventListener(window, 'message', (event) => {
  if (event.origin !== window.location.origin) return
  const index = frames.findIndex((frame) => frame?.contentWindow === event.source)
  if (index === -1) return
  const { type, ...data } = event.data || {}
  if (type === 'commera:select' && index === visibleIndex.value) selectFromPreview(data)
  if (type === 'commera:scroll' && index === visibleIndex.value) emit('scroll', data)
  if (type === 'commera:preview-ready' && index !== visibleIndex.value) {
    const renderNumber = renderNumberOf(index)
    readyRender = renderNumber
    if (renderNumber === latestRender) swapIn(index, renderNumber)
  }
})

const { resolvedColorScheme } = useColorScheme()

defineExpose({ scrollToSection: (position) => post('commera:scroll-to-section', position) })

onMounted(render)
onBeforeUnmount(() => {
  unmounted = true
  stopLoadWait?.()
  clearTimeout(renderingTimer)
  clearTimeout(renderTimeout)
})
watch(() => [state.previewToken, state.language], render)
watch(
  () => state.scrollRequest,
  () => highlight(true),
)
watch(
  () => state.selection,
  () => highlight(false),
  { deep: true },
)
watch(resolvedColorScheme, () => highlight(false))
</script>

<template>
  <div class="relative size-full">
    <iframe
      v-for="(name, index) in FRAME_NAMES"
      :key="name"
      :ref="(element) => (frames[index] = element)"
      :name="name"
      :title="__('Storefront preview')"
      class="absolute inset-0 size-full"
      :class="{ 'pointer-events-none invisible': index !== visibleIndex }"
      :data-preview-frame="index === visibleIndex ? 'visible' : 'hidden'"
      @load="onFrameLoad(index)"
    />
    <div
      v-if="visibleIndex === null && !failed"
      class="absolute inset-0 flex flex-col gap-10 overflow-hidden bg-surface-base p-10"
      role="status"
      :aria-label="__('Loading preview')"
    >
      <Skeleton class="h-10 w-full shrink-0 rounded-5" />
      <Skeleton class="h-1/2 w-full shrink-0 rounded-5" />
      <div class="grid shrink-0 grid-cols-2 gap-6">
        <Skeleton v-for="tile in 2" :key="tile" class="h-80 rounded-5" />
      </div>
    </div>
    <div
      v-if="rendering && visibleIndex !== null"
      data-preview-rendering
      class="absolute inset-0 bg-black-overlay-100"
      role="progressbar"
      :aria-label="__('Updating preview')"
    >
      <div class="h-0.5 overflow-hidden bg-surface-gray-3">
        <div class="preview-progress h-full w-1/3 bg-surface-gray-7" />
      </div>
    </div>
    <div v-if="failed && !rendering" role="alert" class="absolute inset-x-3 bottom-3 flex items-center justify-between gap-2 rounded-4 border border-outline-gray-2 bg-surface-base p-3 text-sm shadow-lg">
      {{ __('Preview out of date. Your changes are kept.') }}
      <Button :label="__('Retry')" @click="render()" />
    </div>
    <form ref="form" method="post" class="hidden">
      <input ref="csrfInput" type="hidden" name="csrf_token" />
    </form>
  </div>
</template>

<style scoped>
.preview-progress {
  animation: preview-progress 1s ease-in-out infinite;
}

@keyframes preview-progress {
  from {
    transform: translateX(-100%);
  }
  to {
    transform: translateX(300%);
  }
}

@media (prefers-reduced-motion: reduce) {
  .preview-progress {
    animation: none;
    width: 100%;
  }
}
</style>
