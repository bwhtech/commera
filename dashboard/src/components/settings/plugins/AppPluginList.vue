<script setup>
import { Badge } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import PluginListSkeleton from './PluginListSkeleton.vue'
import PluginReadError from './PluginReadError.vue'
import PluginRow from './PluginRow.vue'
import { useSettledError } from '../../../data/api'
import { failedDeliveriesLabel } from '../../../data/pluginEvents'
import { __ } from '../../../data/translation'
import { appIcon, pluginAdditions, unloadedAdditions } from '../../../ia/plugins'

const props = defineProps({
  request: { type: Object, required: true },
  plugins: { type: Array, required: true },
  // The app whose screen just closed.
  lastOpened: { type: String, default: null },
})

const emit = defineEmits(['open'])

const error = useSettledError(props.request)

function additionCount(app) {
  const count = pluginAdditions(app).length
  return count === 1 ? __('1 addition') : __('{0} additions', [count])
}

function unloadedLabel(app) {
  const count = unloadedAdditions(app).length
  if (!count) return ''
  return count === 1 ? __('1 not loaded') : __('{0} not loaded', [count])
}
</script>

<template>
  <!-- Only a permission refusal is about the role, anything else is worth another try. -->
  <EmptyState
    v-if="error?.type === 'PermissionError'"
    compact
    icon="lucide-lock"
    :title="__('Hidden from your role')"
    :description="__('Installed plugins are only listed for a System Manager.')"
  />
  <PluginReadError v-else-if="error" :request="request" :error="error" :title="__('App plugins could not be loaded')" />

  <PluginListSkeleton v-else-if="!request.data" />

  <EmptyState
    v-else-if="!plugins.length"
    class="max-sm:!py-5"
    compact
    icon="lucide-package"
    :title="__('No app plugins yet')"
    :description="__('An app that adds to the dashboard shows up here once it is installed.')"
  />

  <ul v-else class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
    <PluginRow
      v-for="app in plugins"
      :key="app.app"
      :icon="appIcon(app.app, app.icon_url)"
      :title="app.title"
      :version="app.version"
      :summary="[additionCount(app)]"
      :takes-focus="app.app === lastOpened"
      @click="emit('open', app.app)"
    >
      <Badge v-if="unloadedLabel(app)" theme="red" variant="subtle" :label="unloadedLabel(app)" />
      <Badge v-if="app.failed_deliveries" theme="red" variant="subtle" :label="failedDeliveriesLabel(app.failed_deliveries)" />
    </PluginRow>
  </ul>
</template>
