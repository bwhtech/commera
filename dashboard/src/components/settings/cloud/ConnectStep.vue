<script setup>
import { onMounted, ref, watch } from 'vue'

const props = defineProps({
  title: { type: String, required: true },
  // What the live line under the button says now. It comes into view when it changes.
  status: { type: String, default: '' },
})

defineEmits(['submit'])

const form = ref(null)

// The field to fix, else the first one. A select is a button, and a waiting step has no field to take focus.
function focus() {
  const find = (selector) => form.value.querySelector(selector)
  const problem = find('[aria-invalid="true"]')
  const field = problem ?? find('input:not(:disabled), [role="combobox"]:not(:disabled)')
  ;(field ?? form.value).focus({ preventScroll: true })
  if (problem) reveal(problem)
}

// With the phone keyboard open a message can be out of sight. The field or button it is about comes into view with it.
function reveal(element) {
  const block = [...form.value.children].find((child) => child.contains(element))
  block.scrollIntoView({ block: 'nearest' })
}

const revealStatus = () => props.status && reveal(form.value.querySelector(':scope > div > [aria-live]'))
watch(() => props.status, revealStatus, { flush: 'post' })
onMounted(() => {
  reveal(form.value.firstElementChild)
  revealStatus()
})

// `disabled` drops the focus to the page, so the form holds it while a request runs.
defineExpose({
  focus,
  focusSubmit: () => form.value.querySelector('[type="submit"]').focus({ preventScroll: true }),
  holdFocus: () => form.value.focus({ preventScroll: true }),
})
</script>

<template>
  <!-- The scroll margin keeps a revealed field out of the fade at the edge. -->
  <form ref="form" class="flex max-w-sm flex-col gap-5 outline-none [&>*]:scroll-my-8" tabindex="-1" novalidate @submit.prevent="$emit('submit')">
    <div>
      <h3 class="text-balance text-base font-semibold text-ink-gray-9">{{ title }}</h3>
      <p class="mt-1 text-pretty text-base leading-5 text-ink-gray-6 [overflow-wrap:anywhere]"><slot name="description" /></p>
    </div>
    <slot />
  </form>
</template>
