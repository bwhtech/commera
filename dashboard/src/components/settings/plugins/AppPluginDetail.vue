<script setup>
import { computed, ref } from 'vue'
import { Alert, Badge, SettingsBody, SettingsRow, Switch, toast } from 'frappe-ui'
import ResponsiveButton from '../../ResponsiveButton.vue'
import PluginDeliveries from './PluginDeliveries.vue'
import PluginHeader from './PluginHeader.vue'
import { trySubmit, useAdminAction } from '../../../data/api'
import { __ } from '../../../data/translation'
import { placeLabel, pluginAdditions, pluginSettingsTabs, settingsTabValue, unloadedAdditions } from '../../../ia/plugins'
import { settings } from '../../../ia/settings'

const props = defineProps({
  // One row of plugins.get_plugins.
  plugin: { type: Object, required: true },
})

const emit = defineEmits(['back', 'changed'])

const settingsTab = computed(() => pluginSettingsTabs().find((tab) => tab.value === settingsTabValue(props.plugin.app)))
const additions = computed(() => pluginAdditions(props.plugin))
const unloaded = computed(() => unloadedAdditions(props.plugin))
const unloadedTitle = computed(() => {
  const count = unloaded.value.length
  return count === 1 ? __('1 addition could not be loaded') : __('{0} additions could not be loaded', [count])
})

// The file's place in the app's code, which is what its developer looks for.
function additionPath({ place, name }) {
  return place ? `${place}/${name}` : name
}

// Failures are what a merchant opens this for. Decided once, so a retry that clears them does not move the page.
const failuresFirst = Boolean(props.plugin.failed_deliveries)
const isOnStorefront = ref(props.plugin.storefront)
const storefrontSave = useAdminAction('plugins.set_storefront_enabled')

// Saves on change like every settings switch; a refused save puts the switch back.
async function setStorefront(enabled) {
  const { app, title } = props.plugin
  isOnStorefront.value = enabled
  if (!(await trySubmit(storefrontSave, { app, enabled }))) {
    isOnStorefront.value = !enabled
    return
  }
  emit('changed')
  toast.success(enabled ? __('{0} now runs on your storefront', [title]) : __('{0} is off your storefront', [title]))
}
</script>

<template>
  <PluginHeader :title="plugin.title" @back="emit('back')">
    <template v-if="plugin.version" #suffix>
      <span class="shrink-0 text-sm text-ink-gray-6" :aria-label="__('Version {0}', [plugin.version])">{{ plugin.version }}</span>
    </template>
    <template v-if="settingsTab" #actions>
      <ResponsiveButton :label="__('Open settings')" icon="lucide-settings" @click="settings.tab = settingsTab.value" />
    </template>
  </PluginHeader>

  <SettingsBody v-scroll-fade class="text-balance">
    <Alert v-if="unloaded.length" class="mb-2 !bg-surface-gray-2" theme="red" :title="unloadedTitle">
      <template #description>
        {{ __('Ask the developer of this app for a fix.') }}
        <details class="group mt-1.5">
          <summary class="flex w-fit cursor-pointer list-none items-center gap-1 text-sm text-ink-gray-6 [&::-webkit-details-marker]:hidden">
            {{ __('Technical details') }}
            <span
              class="lucide-chevron-right size-3.5 group-open:rotate-90 rtl:-scale-x-100 rtl:group-open:-rotate-90"
              aria-hidden="true"
            />
          </summary>
          <p v-for="addition in unloaded" :key="`${addition.place}/${addition.name}`" class="mt-1 break-words font-mono text-xs text-ink-gray-6">
            <bdi dir="ltr">{{ additionPath(addition) }}: {{ addition.error }}</bdi>
          </p>
        </details>
      </template>
    </Alert>

    <SettingsRow
      v-if="plugin.storefront !== null"
      class="border-b border-outline-gray-1"
      :title="__('Run on the storefront')"
      :description="__('Adds scripts or blocks to your store pages, such as a popup or a banner.')"
    >
      <Switch class="touch-target" size="sm" :model-value="isOnStorefront" :disabled="storefrontSave.loading" @update:model-value="setStorefront" />
    </SettingsRow>

    <PluginDeliveries v-if="failuresFirst" class="mt-8 first:mt-2" :plugin="plugin" @retried="emit('changed')" />

    <section class="mt-8 first:mt-2">
      <h3 class="text-base font-semibold text-ink-gray-8">{{ __('What it adds') }}</h3>
      <ul v-if="additions.length" class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
        <li v-for="addition in additions" :key="`${addition.place}/${addition.name}`" class="flex items-center gap-3 py-2.5">
          <p class="min-w-0 flex-1 break-words text-base text-ink-gray-8">{{ addition.label }}</p>
          <Badge v-if="addition.error" class="shrink-0" theme="red" variant="subtle" :label="__('Not loaded')" />
          <p class="shrink-0 text-sm text-ink-gray-6">{{ placeLabel(addition.place) }}</p>
        </li>
      </ul>
      <p v-else class="mt-1 text-p-base text-ink-gray-6">{{ __('Nothing on the dashboard. It may still act on changes in your store.') }}</p>
    </section>

    <PluginDeliveries v-if="!failuresFirst" class="mt-8" :plugin="plugin" @retried="emit('changed')" />
  </SettingsBody>
</template>
