<script setup>
import { computed, onMounted, useTemplateRef } from 'vue'
import { Button } from 'frappe-ui'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'

const props = defineProps({
  title: { type: String, required: true },
})

const emit = defineEmits(['back'])

const words = computed(() => {
  const all = props.title.split(' ')
  const last = all.pop()
  // A longer word may need to break to fit a phone.
  return { start: all.join(' '), last, isShort: last.length <= 16 }
})

// The row that opened this screen is gone, so focus moves to the heading instead of falling to <body>.
const heading = useTemplateRef('heading')
onMounted(() => heading.value.focus({ preventScroll: true }))
</script>

<template>
  <!-- The default slot, not #actions: frappe-ui's header drops #actions once a default slot is given. -->
  <SettingsPanelHeader>
    <div class="flex min-w-0 flex-wrap items-start gap-x-3 gap-y-2 sm:flex-nowrap">
      <div class="flex min-w-0 max-w-full flex-auto items-start gap-2">
        <!-- -ms-1.5 lines the arrow up with the text below it, past the button's own padding. -->
        <Button
          class="touch-target -ms-1.5 -me-1 shrink-0"
          variant="ghost"
          icon="lucide-arrow-left rtl:-scale-x-100"
          :label="__('Back to plugins')"
          @click="emit('back')"
        />
        <!-- One text flow, and the last word never breaks from the suffix, so a badge is not left alone on a line. -->
        <div class="min-w-0 text-balance break-words py-0.5 text-lg !leading-6">
          <h2 ref="heading" tabindex="-1" class="inline font-semibold text-ink-gray-8">
            {{ words.start }}
            <span :class="{ 'whitespace-nowrap': words.isShort }">
              {{ words.last }}
              <span v-if="$slots.suffix" class="relative -top-px ms-1 inline-flex align-middle font-normal"><slot name="suffix" /></span>
            </span>
          </h2>
        </div>
      </div>
      <div v-if="$slots.actions" class="ms-auto flex shrink-0 items-center gap-2"><slot name="actions" /></div>
    </div>
  </SettingsPanelHeader>
</template>
