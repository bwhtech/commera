<script setup>
import { Badge, Button, Icon } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import SettingsSkeleton from '../SettingsSkeleton.vue'
import { pluginSummary, stateBadge } from '../../../data/customPluginState'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { lucideIcon } from '../../../ia/plugins'

defineProps({
  request: { type: Object, required: true },
  plugins: { type: Array, required: true },
  // A plugin was just added, and the list has not been read since.
  isIncomplete: { type: Boolean, default: false },
})

const emit = defineEmits(['open'])
</script>

<template>
  <EmptyState
    v-if="request.error && (!request.data || isIncomplete)"
    compact
    icon="lucide-triangle-alert"
    :title="__('Custom plugins could not be loaded')"
    :description="errorMessage(request.error)"
  >
    <Button :label="__('Try again')" :loading="request.loading" @click="request.reload()" />
  </EmptyState>

  <SettingsSkeleton v-else-if="!request.data" :rows="2" />

  <EmptyState
    v-else-if="!plugins.length"
    compact
    icon="lucide-blocks"
    :title="__('No custom plugins yet')"
    :description="__('Build a small tool in Studio, such as a returns tracker, and use it in the dashboard.')"
  />

  <ul v-else class="divide-y divide-outline-gray-1">
    <li v-for="plugin in plugins" :key="plugin.name" class="flex items-center gap-3 py-3">
      <Icon :name="lucideIcon(plugin.icon)" class="size-4 shrink-0 text-ink-gray-6" />
      <div class="min-w-0 flex-1">
        <p class="truncate text-base text-ink-gray-8">{{ plugin.title }}</p>
        <p class="mt-1 truncate text-sm text-ink-gray-5">{{ pluginSummary(plugin) }}</p>
      </div>
      <Badge class="shrink-0" variant="subtle" v-bind="stateBadge(plugin)" />
      <Button
        class="shrink-0"
        :label="__('Edit')"
        :aria-label="__('Edit {0}', [plugin.title])"
        @click="emit('open', plugin.name)"
      />
    </li>
  </ul>
</template>
