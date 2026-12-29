<script setup>
import { computed, onMounted, ref } from 'vue'
import { Button, Progress } from 'frappe-ui'
import { formatVariantStage } from '../data/variantJob'
import { __ } from '../data/translation'

const props = defineProps({
  progress: { type: Object, required: true },
  retrying: { type: Boolean, default: false },
})
const emit = defineEmits(['retry'])

const root = ref(null)
const isFailed = computed(() => props.progress.status === 'failed')
const label = computed(() => formatVariantStage(props.progress))
const percent = computed(() => Math.max(0, Math.min(100, Math.round(props.progress.percent ?? 0))))

onMounted(() => root.value?.scrollIntoView({ block: 'nearest' }))
</script>

<template>
  <div
    ref="root"
    class="rounded-4 border p-3"
    :class="isFailed ? 'border-outline-red-3 bg-surface-red-1' : 'border-outline-gray-1 bg-surface-gray-1'"
    data-variant-job-progress
    :role="isFailed ? 'alert' : 'status'"
    aria-live="polite"
  >
    <div class="flex items-center justify-between gap-3 text-p-sm">
      <span class="min-w-0 break-words" :class="isFailed ? 'text-ink-red-7' : 'truncate text-ink-gray-8'">
        {{ label }}
      </span>
      <Button
        v-if="isFailed && progress.can_retry"
        class="shrink-0"
        size="sm"
        variant="subtle"
        :label="__('Retry')"
        :loading="retrying"
        @click="emit('retry')"
      />
      <span v-else-if="!isFailed" class="shrink-0 text-ink-gray-6 tabular-nums">{{ percent }}%</span>
    </div>
    <Progress v-if="!isFailed" :value="percent" size="sm" class="mt-2" />
  </div>
</template>
