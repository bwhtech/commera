<script setup>
import { revealInPage } from '../../utils/revealInPage'

// A field that comes and goes: it opens its own room instead of jolting what sits below it.
const props = defineProps({
  open: { type: Boolean, required: true },
  // Where its own space sits: above it, above it on phones only (a grid's second column), or below it.
  gap: { type: String, default: 'above', validator: (value) => ['above', 'column', 'below'].includes(value) },
  // For a field a button asked for: the cursor goes into it. A radio's follow-up leaves focus on the radio.
  focus: { type: Boolean, default: false },
})

const GAPS = { above: 'pb-1 pt-4', column: 'pb-1 max-sm:pt-4', below: 'pb-5' }

function focusFirstField(element) {
  if (props.focus) element.querySelector('input, select, textarea, button')?.focus({ preventScroll: true })
}

// Once at its full height, a field that opened past the edge comes into view.
function showField(element) {
  if (props.focus) revealInPage(element)
}
</script>

<template>
  <Transition
    enter-active-class="transition-[grid-template-rows,opacity] duration-200 ease-out-strong motion-reduce:transition-opacity"
    enter-from-class="!grid-rows-[0fr] opacity-0"
    leave-active-class="transition-[grid-template-rows,opacity] duration-150 ease-out-strong motion-reduce:transition-opacity"
    leave-to-class="!grid-rows-[0fr] opacity-0"
    @enter="focusFirstField"
    @after-enter="showField"
  >
    <!-- !mt-0 with the gap inside, so the space beside the field opens and closes with it. -->
    <div v-if="open" class="!mt-0 grid min-w-0 grid-rows-[1fr]">
      <!-- The 4px bleed keeps a focused field's outline out of the clip. -->
      <div class="-mx-1 min-h-0 min-w-0 overflow-hidden px-1">
        <div :class="GAPS[gap]"><slot /></div>
      </div>
    </div>
  </Transition>
</template>
