<script setup>
import { onBeforeUnmount, ref } from 'vue'
import { toast } from 'frappe-ui'
import { __ } from '../../data/translation'

const props = defineProps({
  name: { type: String, required: true },
  version: { type: String, required: true },
  iconFirst: { type: Boolean, default: false },
})

const isCopied = ref(false)
let copiedTimer

async function copyVersion() {
  clearTimeout(copiedTimer)
  try {
    await navigator.clipboard.writeText(`${props.name} ${props.version}`)
    isCopied.value = true
    copiedTimer = setTimeout(() => (isCopied.value = false), 1600)
  } catch {
    isCopied.value = false
    toast.error(__('Could not copy the version'))
  }
}

onBeforeUnmount(() => clearTimeout(copiedTimer))
</script>

<template>
  <button
    type="button"
    class="group/version -mx-1.5 -my-1 inline-flex touch-manipulation items-center gap-1.5 rounded-4 px-1.5 py-1 text-base tabular-nums text-ink-gray-6 transition-colors hover:bg-surface-alpha-gray-2 hover:text-ink-gray-8 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
    :class="{ 'flex-row-reverse': iconFirst }"
    :aria-label="`${__('Copy {0} version', [name])}, ${version}`"
    @click="copyVersion"
  >
    <span dir="ltr">{{ version }}</span>
    <span
      class="grid transition-opacity group-hover/version:opacity-100 group-focus-visible/version:opacity-100"
      :class="isCopied ? 'opacity-100' : 'opacity-0'"
      aria-hidden="true"
    >
      <span
        class="lucide-copy col-start-1 row-start-1 size-3.5 transition duration-150 ease-out"
        :class="{ 'scale-75 opacity-0': isCopied }"
      />
      <span
        class="lucide-check col-start-1 row-start-1 size-3.5 text-ink-green-7 transition duration-150 ease-out"
        :class="{ 'scale-75 opacity-0': !isCopied }"
      />
    </span>
    <span class="sr-only" aria-live="polite">{{ isCopied ? __('Copied') : '' }}</span>
  </button>
</template>
