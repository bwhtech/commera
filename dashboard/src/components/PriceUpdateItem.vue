<script setup>
import { computed, ref } from 'vue'
import TimeAgo from '@framework/ui/components/ActivityTimeline/TimeAgo.vue'
import { __ } from '../data/translation'

const props = defineProps({
  activity: { type: Object, required: true },
})

const expanded = ref(false)

const changes = computed(() =>
  props.activity.data.content
    .replace(/<[^>]+>/g, '')
    .split(': ')
    .pop()
    .split(', ')
    .filter((count) => !count.startsWith('0 ')),
)
</script>

<template>
  <div class="flex flex-1 flex-col gap-1.5 ps-[13px] text-base font-medium leading-6 text-ink-gray-5">
    <div class="flex items-start gap-1.5">
      <button
        type="button"
        class="min-w-0 break-words text-start hover:text-ink-gray-7"
        :aria-expanded="expanded"
        @click="expanded = !expanded"
      >
        <span class="text-ink-gray-8">{{ activity.author?.fullname }}</span>
        {{ __('updated prices') }}
        <span
          :class="[expanded ? 'lucide-chevron-up' : 'lucide-chevron-down', 'ms-1 inline-block size-3.5 align-[-2px]']"
          aria-hidden="true"
        />
      </button>
      <TimeAgo :timestamp="activity.timestamp" class="ms-auto shrink-0 text-sm" />
    </div>
    <div v-if="expanded" class="flex flex-col gap-1.5">
      <span v-for="change in changes" :key="change">{{ change }}</span>
    </div>
  </div>
</template>
