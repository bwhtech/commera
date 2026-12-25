<script setup>
import { Badge } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import PluginListSkeleton from './PluginListSkeleton.vue'
import PluginReadError from './PluginReadError.vue'
import PluginRow from './PluginRow.vue'
import { useSettledError } from '../../../data/api'
import { pluginSummary, stateBadge } from '../../../data/customPluginState'
import { __ } from '../../../data/translation'
import { lucideIcon } from '../../../ia/plugins'

const props = defineProps({
  request: { type: Object, required: true },
  plugins: { type: Array, required: true },
  // A plugin was just added, and the list has not been read since.
  isIncomplete: { type: Boolean, default: false },
  // The plugin whose screen just closed.
  lastOpened: { type: String, default: null },
})

const emit = defineEmits(['open'])

const error = useSettledError(props.request)
</script>

<template>
  <PluginReadError
    v-if="error && (!request.data || isIncomplete)"
    :request="request"
    :error="error"
    :title="__('Custom plugins could not be loaded')"
  />

  <PluginListSkeleton v-else-if="!request.data" />

  <EmptyState
    v-else-if="!plugins.length"
    class="max-sm:!py-5"
    compact
    icon="lucide-blocks"
    :title="__('No custom plugins yet')"
    :description="__('Build a small tool in Studio, such as a returns tracker, and use it in the dashboard.')"
  />

  <ul v-else class="mt-2 divide-y divide-outline-gray-1 border-y border-outline-gray-1">
    <PluginRow
      v-for="plugin in plugins"
      :key="plugin.name"
      :icon="lucideIcon(plugin.icon)"
      :title="plugin.title"
      :summary="pluginSummary(plugin)"
      :takes-focus="plugin.name === lastOpened"
      @click="emit('open', plugin.name)"
    >
      <Badge variant="subtle" v-bind="stateBadge(plugin)" />
    </PluginRow>
  </ul>
</template>
