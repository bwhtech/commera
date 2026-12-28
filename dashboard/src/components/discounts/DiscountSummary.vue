<script setup>
import { computed } from 'vue'
import { launchLine, summaryLines, typeLine } from '../../data/discounts'
import { __ } from '../../data/translation'

const props = defineProps({
  discount: { type: Object, required: true },
  // Below the form the page has said this at its top already.
  launch: { type: Boolean, default: true },
})

const type = computed(() => (props.launch ? typeLine(props.discount) : null))
</script>

<template>
  <section class="px-4 py-4">
    <h2 class="text-base-semibold text-ink-gray-8">{{ __('Summary') }}</h2>
    <p v-if="type" class="mt-0.5 text-p-sm text-ink-gray-6">{{ type }}</p>
    <ul class="mt-2 list-disc space-y-1 ps-4 text-p-base text-ink-gray-8 marker:text-ink-gray-4">
      <li v-for="line in summaryLines(discount)" :key="line" class="break-words">{{ line }}</li>
    </ul>
    <p v-if="launch && !discount.name" id="discount-launch" class="mt-3 text-p-sm text-ink-gray-7">{{ launchLine(discount) }}</p>
  </section>
</template>
