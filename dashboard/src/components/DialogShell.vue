<script setup>
// Dialog on desktop, BottomSheet on phones. The caller owns the close policy through
// update:open or onClose, including confirmation before dropping unsaved work.
import { computed, defineComponent, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { BottomSheet, Button, Dialog } from 'frappe-ui'
import { DialogTitle, injectDialogRootContext } from 'reka-ui'
import { useDialogLayer } from '../utils/dialogLayers'
import { endStaleSheetGestures } from '../utils/sheetGesture'
import { useIsMobile } from '../utils/useIsMobile'

const props = defineProps({
  title: { type: String, required: true },
  size: { type: String, default: 'xl' },
  // `top` pins a tall, step-by-step dialog under the window's top edge, so it does not jump as
  // each step's body changes height.
  position: { type: String, default: 'center' },
  // Escape and a click outside (and, on a phone, a swipe down) ask to close.
  dismissible: { type: Boolean, default: true },
  // Use 'always' for a sheet with no Cancel action, 'desktop' when the sheet has Cancel,
  // and 'none' when only the flow's own buttons can close it.
  closeButton: { type: String, default: 'desktop' },
  closeDisabled: { type: Boolean, default: false },
  // A confirm reads as one block; a form's footer is set off from the fields above it.
  footerDivider: { type: Boolean, default: true },
  // Marks the body for frappe-ui Dialog's open focus: its first control takes focus instead of
  // the ×. Desktop only: a sheet focuses itself, so a phone's keyboard stays down until a tap.
  focusBody: { type: Boolean, default: false },
  // If opening the dialog removed its trigger, reka returns focus to the body.
  // The caller can supply a replacement target, such as the originating Collection select.
  returnFocus: { type: Function, default: null },
  onClose: { type: Function, default: null },
})

const open = defineModel('open', { type: Boolean, required: true })

const isMobile = useIsMobile()

// Mount on open and keep the shell through after-leave. A pre-mounted dialog's body container
// can be hidden from assistive technology by the aria-hidden sweep of a later dialog.
const rendered = ref(open.value)
watch(open, (value) => {
  if (value) rendered.value = true
})

function onAfterLeave() {
  if (open.value) return
  rendered.value = false
  restoreFocus()
}

// Give reka a frame to restore focus after unmount. Never steal it from another control.
function restoreFocus() {
  if (!props.returnFocus) return
  requestAnimationFrame(() => {
    const active = document.activeElement
    if (active && active !== document.body) return
    props.returnFocus()
  })
}

// Reserve the Dialog's vertical padding and margins, plus 2rem for the pinned position.
// dvh keeps the footer visible when browser chrome reduces the available height.
const PANEL_HEIGHTS = {
  center: 'max-h-[calc(100dvh-6rem)]',
  top: 'max-h-[calc(100dvh-8rem)]',
}

const showDesktopClose = computed(() => props.closeButton !== 'none')
const showSheetClose = computed(() => props.closeButton === 'always')

function requestClose() {
  if (props.closeDisabled) return
  if (props.onClose) props.onClose()
  else open.value = false
}

const desktopBody = ref(null)
const sheetBody = ref(null)

// Reset on step changes. The sheet scrolls the body’s parent, the desktop dialog its body.
function scrollToTop() {
  const scroller = isMobile.value ? sheetBody.value?.parentElement : desktopBody.value
  scroller?.scrollTo({ top: 0 })
}

defineExpose({ scrollToTop })

// A dialog opened over this one (a "Discard changes?", a "New collection") covers it.
const isCovered = useDialogLayer(open)

// Applying inert to a focused subtree drops focus on the body. Wait for focus to move first.
function whenFocusLeaves(element, callback) {
  if (!element.contains(document.activeElement)) {
    callback()
    return null
  }
  const stop = () => document.removeEventListener('focusin', onFocusIn)
  function onFocusIn() {
    if (element.contains(document.activeElement)) return
    stop()
    callback()
  }
  document.addEventListener('focusin', onFocusIn)
  return stop
}

// Recheck on reka and frappe-ui upgrades. The sheet overrides accessible labels and descriptions,
// and reka exempts live-region ancestors from aria-hidden, so covered dialogs need inert.
const ContentAttributes = defineComponent({
  props: {
    covered: { type: Boolean, default: false },
    // A BottomSheet: its mouse gestures are guarded (see utils/sheetGesture.js).
    sheet: { type: Boolean, default: false },
  },
  setup(attributeProps) {
    const context = injectDialogRootContext()
    const content = ref(null)
    let stopWaiting = null
    let stopGestureGuard = null

    function cover(covered) {
      stopWaiting?.()
      stopWaiting = null
      const element = content.value
      if (!element) return
      if (covered) stopWaiting = whenFocusLeaves(element, () => (element.inert = true))
      else element.inert = false
    }

    onMounted(async () => {
      // reka hands its content element to the context in its own onMounted, which runs after this
      // child's.
      await nextTick()
      const element = context.contentElement?.value
      // Until reka has a content element it holds a placeholder comment (nodeType 8), or nothing.
      if (element?.nodeType !== 1) return
      content.value = element
      element.setAttribute('aria-modal', 'true')
      if (element.hasAttribute('aria-labelledby')) element.removeAttribute('aria-label')
      if (!element.hasAttribute('aria-describedby') && document.getElementById(context.descriptionId)) {
        element.setAttribute('aria-describedby', context.descriptionId)
      }
      cover(attributeProps.covered)
      if (attributeProps.sheet) stopGestureGuard = endStaleSheetGestures(element)
    })
    watch(() => attributeProps.covered, cover)
    onBeforeUnmount(() => {
      cover(false)
      stopGestureGuard?.()
    })

    return () => null
  },
})
</script>

<template>
  <!-- The built-in sheet title sits in the grab handle, separate from the close button and description. -->
  <BottomSheet
    v-if="rendered && isMobile"
    v-model:open="open"
    :dismissible="props.dismissible"
    @after-leave="onAfterLeave"
  >
    <ContentAttributes :covered="isCovered" sheet />
    <!-- The sheet scrolls its contents together. Keep both edges above positioned content
         such as the sticky column in OptionSizeGrid. -->
    <div class="sticky top-0 z-20 bg-surface-base px-4 pb-4 text-center">
      <!-- Match the sheet title and balance the close button with a spacer to centre the text. -->
      <div class="flex items-start gap-2 pt-2">
        <span v-if="showSheetClose" class="size-7 shrink-0" aria-hidden="true" />
        <slot name="title">
          <DialogTitle class="min-w-0 flex-1 text-3xl-semibold text-ink-gray-9">{{ props.title }}</DialogTitle>
        </slot>
        <Button
          v-if="showSheetClose"
          class="touch-target shrink-0"
          variant="ghost"
          icon="lucide-x"
          :aria-label="__('Close')"
          :disabled="props.closeDisabled"
          @click="requestClose"
        />
      </div>
      <slot name="header" />
    </div>
    <div ref="sheetBody" class="px-4 pb-5">
      <slot />
    </div>
    <!-- pb: the home-indicator inset on a notched phone, or 1rem where it is smaller (the same
         rule as frappe-ui's MobileNav). -->
    <div
      v-if="$slots.footer"
      class="sticky bottom-0 z-20 bg-surface-base px-4 pb-[max(1rem,env(safe-area-inset-bottom))] pt-3"
      :class="{ 'border-t border-outline-gray-1': props.footerDivider }"
    >
      <!-- A thumb needs a taller target than a pointer: frappe-ui's lg is 40px. -->
      <slot name="footer" button-size="lg" />
    </div>
  </BottomSheet>

  <Dialog
    v-else-if="rendered"
    v-model:open="open"
    :size="props.size"
    :position="props.position"
    :padding-top="props.position === 'top' ? '2rem' : undefined"
    bare
    :dismissible="props.dismissible"
    @after-leave="onAfterLeave"
  >
    <ContentAttributes :covered="isCovered" />
    <div class="flex flex-col" :class="PANEL_HEIGHTS[props.position]">
      <div class="px-6 pb-4 pt-5">
        <div class="flex items-start gap-3">
          <!-- reka's DialogTitle carries the id the dialog's aria-labelledby points at. -->
          <slot name="title">
            <DialogTitle class="min-w-0 flex-1 text-2xl-semibold text-ink-gray-8">{{ props.title }}</DialogTitle>
          </slot>
          <Button
            v-if="showDesktopClose"
            class="-mt-0.5"
            variant="ghost"
            icon="lucide-x"
            :aria-label="__('Close')"
            :disabled="props.closeDisabled"
            @click="requestClose"
          />
        </div>
        <slot name="header" />
      </div>

      <div ref="desktopBody" v-scroll-fade class="min-h-0 flex-1 overflow-y-auto px-6 pb-6" :autofocus="props.focusBody">
        <slot />
      </div>

      <div
        v-if="$slots.footer"
        class="px-6"
        :class="props.footerDivider ? 'border-t border-outline-gray-1 py-4' : 'pb-6'"
      >
        <slot name="footer" button-size="sm" />
      </div>
    </div>
  </Dialog>
</template>
