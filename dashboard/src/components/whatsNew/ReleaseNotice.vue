<script setup>
import { Button, Tooltip } from 'frappe-ui'
import { dismissRelease, latestRelease, showReleaseNotice, whatsNewOpen } from '../../ia/whatsNew'
import { __ } from '../../data/translation'

defineProps({ collapsed: Boolean })
</script>

<template>
  <div v-if="showReleaseNotice" class="relative mt-3 shrink-0">
    <Tooltip v-if="collapsed" :text="__('What\'s new')">
      <Button class="w-full" variant="ghost" :aria-label="__('What\'s new')" @click="whatsNewOpen = true">
        <template #icon>
          <span class="lucide-circle-play size-4 text-ink-gray-8" aria-hidden="true" />
        </template>
      </Button>
    </Tooltip>
    <template v-else>
      <button
        type="button"
        aria-haspopup="dialog"
        class="flex w-full touch-manipulation items-center gap-2.5 rounded-6 border border-outline-alpha-gray-1 bg-surface-base py-2.5 ps-3 pe-9 text-start max-sm:pe-12 transition-colors can-hover:hover:border-outline-gray-3 focus-visible:ring-2 focus-visible:ring-outline-gray-3"
        @click="whatsNewOpen = true"
      >
        <span class="lucide-circle-play size-5 shrink-0 text-ink-gray-8" aria-hidden="true" />
        <span class="min-w-0">
          <span class="block text-sm-medium text-ink-gray-6">{{ __("What's new") }}</span>
          <bdi :lang="latestRelease.language" class="mt-0.5 line-clamp-2 text-p-base font-medium text-ink-gray-9">
            {{ latestRelease.title }}
          </bdi>
        </span>
      </button>
      <Button
        class="absolute end-1 top-1/2 -translate-y-1/2 max-sm:size-11"
        variant="ghost"
        icon="lucide-x"
        :aria-label="__('Dismiss this update')"
        @click="dismissRelease"
      />
    </template>
  </div>
</template>
