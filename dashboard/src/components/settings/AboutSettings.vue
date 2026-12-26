<script setup>
import { onBeforeUnmount, ref } from 'vue'
import { Button, SettingsBody, SettingsRow } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import { bootValue } from '../../data/boot'
import { __ } from '../../data/translation'
import { onSettingsClose } from '../../ia/settings'

const versions = [
  { name: 'Commera', version: bootValue('app_version', '') },
  { name: 'ERPNext', version: bootValue('erpnext_version', '') },
  { name: 'Frappe Framework', version: bootValue('frappe_version', '') },
]
const versionsText = versions.map(({ name, version }) => `${name} ${version}`).join('\n')

const links = [
  { label: __("What's new"), url: 'https://commera.app/changelog/' },
  { label: __('Documentation'), url: 'https://docs.bwh.tech/commera' },
  {
    label: __('Report an issue'),
    url: `https://github.com/bwhtech/commera/issues/new?body=${encodeURIComponent(`\n\n${versionsText}`)}`,
  },
]

const copyStates = [
  { name: 'idle', icon: 'lucide-copy', label: __('Copy versions') },
  { name: 'copied', icon: 'lucide-check', label: __('Copied') },
  { name: 'failed', icon: 'lucide-triangle-alert', label: __('Copy failed') },
]
const copyState = ref('idle')
let copyStateTimer

async function copyVersions() {
  clearTimeout(copyStateTimer)
  try {
    await navigator.clipboard.writeText(versionsText)
    copyState.value = 'copied'
    copyStateTimer = setTimeout(() => (copyState.value = 'idle'), 2000)
  } catch {
    copyState.value = 'failed'
  }
}

onSettingsClose(() => (copyState.value = 'idle'))
onBeforeUnmount(() => clearTimeout(copyStateTimer))
</script>

<template>
  <SettingsPanelHeader :title="__('About')">
    <template #actions>
      <Button
        class="-mt-1 touch-manipulation max-sm:-mt-3 max-sm:h-11"
        :theme="copyState === 'failed' ? 'red' : 'gray'"
        @click="copyVersions"
      >
        <span class="grid" aria-live="polite">
          <span
            v-for="state in copyStates"
            :key="state.name"
            class="col-start-1 row-start-1 flex items-center justify-center gap-2 transition-opacity duration-75 ease-out"
            :class="state.name === copyState ? 'delay-75' : 'opacity-0'"
            :aria-hidden="state.name !== copyState"
          >
            <span :class="[state.icon, 'size-4']" aria-hidden="true" />
            {{ state.label }}
          </span>
        </span>
      </Button>
    </template>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <div class="divide-y divide-outline-gray-1 border-b border-outline-gray-1">
      <SettingsRow v-for="app in versions" :key="app.name" :title="app.name">
        <span dir="ltr" class="select-text text-base tabular-nums leading-tighter text-ink-gray-8">{{ app.version }}</span>
      </SettingsRow>
    </div>

    <div class="max-sm:mt-4 max-sm:divide-y max-sm:divide-outline-gray-1 sm:flex sm:gap-1 sm:pt-3.5">
      <Button
        v-for="link in links"
        :key="link.url"
        class="touch-manipulation sm:first:-ms-2 max-sm:h-11 max-sm:w-full max-sm:justify-between max-sm:rounded-none max-sm:px-0"
        variant="ghost"
        :label="link.label"
        :href="link.url"
      >
        <template #suffix>
          <span class="lucide-external-link size-4 text-ink-gray-5" aria-hidden="true" />
        </template>
      </Button>
    </div>
  </SettingsBody>
</template>
