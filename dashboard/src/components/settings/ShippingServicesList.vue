<script setup>
import { Badge, Button, Switch } from 'frappe-ui'
import IntegrationLogo from '../integrations/IntegrationLogo.vue'
import DeliveryOptionRow from './DeliveryOptionRow.vue'
import { __ } from '../../data/translation'

defineProps({
  // One per provider: Offline first, then connected carriers, then the rest.
  groups: { type: Array, required: true },
  rowCounts: { type: Object, default: () => ({}) },
  busy: { type: Boolean, default: false },
})

defineEmits([
  'add-service',
  'edit',
  'delete',
  'toggle',
  'add-to-rule',
  'configure',
  'connect',
  'toggle-carrier',
])
</script>

<template>
  <div class="flex flex-col gap-3">
    <section
      v-for="group in groups"
      :key="group.key"
      class="rounded-6 border border-outline-gray-2"
      :aria-label="group.label"
    >
      <div class="flex items-center gap-3 px-3 py-2.5">
        <div class="flex min-w-0 flex-1 items-center gap-3" :class="{ 'opacity-60': group.dimmed }">
          <div
            v-if="!group.card"
            class="flex h-7 w-[4.5rem] shrink-0 items-center justify-center rounded-5 border border-outline-gray-2 bg-surface-gray-2"
          >
            <span class="lucide-truck size-4 text-ink-gray-6" aria-hidden="true" />
          </div>
          <IntegrationLogo
            v-else
            :slug="group.card.slug"
            :label="group.card.label"
            :logo="group.card.logo ?? ''"
            size="sm"
          />

          <div class="min-w-0 flex-1">
            <div class="flex items-center gap-2">
              <p class="truncate text-base font-medium text-ink-gray-8">{{ group.label }}</p>
              <Badge v-if="group.badge" :label="group.badge.label" :theme="group.badge.theme" variant="subtle" />
            </div>
            <p v-if="group.subtitle" class="mt-0.5 truncate text-sm text-ink-gray-5">{{ group.subtitle }}</p>
          </div>
        </div>

        <div v-if="group.card" class="ms-auto flex shrink-0 items-center gap-2">
          <template v-if="group.connected">
            <Button :label="__('Settings')" @click="$emit('configure', group.card.slug)" />
            <Switch
              :model-value="true"
              size="sm"
              :disabled="busy"
              :aria-label="__('Turn off {0}', [group.label])"
              @update:model-value="$emit('toggle-carrier', group.card, $event)"
            />
          </template>
          <Button
            v-else-if="group.card.available"
            :label="__('Connect')"
            :disabled="busy"
            @click="$emit('connect', group.card)"
          />
        </div>
      </div>

      <div v-if="group.services.length || group.canAdd" class="border-t border-outline-gray-1 px-3">
        <div class="divide-y divide-outline-gray-1">
          <DeliveryOptionRow
            v-for="option in group.services"
            :key="option.name"
            :option="option"
            :row-count="rowCounts[option.name] ?? 0"
            :busy="busy"
            @edit="$emit('edit', $event)"
            @delete="$emit('delete', $event)"
            @toggle="$emit('toggle', option, $event)"
            @add-to-rule="$emit('add-to-rule', $event)"
          />
        </div>
        <div v-if="group.canAdd" class="py-2" :class="{ 'border-t border-outline-gray-1': group.services.length }">
          <Button
            :label="__('Add {0} service', [group.label])"
            icon-left="lucide-plus"
            variant="ghost"
            @click="$emit('add-service', group.provider)"
          />
        </div>
      </div>
    </section>
  </div>
</template>
