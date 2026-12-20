<script setup>
import { computed, onMounted, ref } from 'vue'
import { Progress } from 'frappe-ui'
import { formatVariantStage } from '../data/variantJob'

const props = defineProps({
  progress: { type: Object, required: true },
})

const root = ref(null)
const label = computed(() => formatVariantStage(props.progress))
const percent = computed(() => Math.max(0, Math.min(100, Math.round(props.progress.percent ?? 0))))

onMounted(() => root.value?.scrollIntoView({ block: 'nearest' }))
</script>

<template>
  <div
    ref="root"
    class="rounded-4 border border-outline-gray-1 bg-surface-gray-1 p-3"
    data-variant-job-progress
    role="status"
    aria-live="polite"
  >
    <div class="flex items-center justify-between gap-2 text-p-sm">
      <span class="min-w-0 truncate text-ink-gray-8">{{ label }}</span>
      <span class="shrink-0 text-ink-gray-6 tabular-nums">{{ percent }}%</span>
    </div>
    <Progress :value="percent" size="sm" class="mt-2" />
  </div>
</template>
