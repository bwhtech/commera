<script setup>
/**
 * One delivery option, as the shopper will meet it: the name they read at checkout, what
 * it costs them, and where the price comes from. The switch is the only thing on the row
 * an owner reaches for daily, so it sits furthest right, past the two rarer actions.
 */
import { computed } from 'vue'
import { Badge, Button, Dropdown, Switch } from 'frappe-ui'
import { priceSummary } from '../../data/deliveryOptions'
import { __ } from '../../data/translation'

const props = defineProps({
  option: { type: Object, required: true },
  busy: { type: Boolean, default: false },
  // No price step, no provider and no backup charge: checkout has no price to show for it.
  hidden: { type: Boolean, default: false },
})

defineEmits(['edit', 'delete', 'toggle'])

const price = computed(() => priceSummary(props.option))
const isLive = computed(() => props.option.price_type === 'Live')

const source = computed(() => props.option.carrier || props.option.provider || __('Own delivery'))

// Frappe answers 1/0. Handed straight to a Switch, reka never reads a non-boolean as its
// starting state: the thumb renders on from `data-state` while its internal value stays
// false, so the first click emits `true` on an option that is already on and the row will
// not switch off at all.
const isOn = computed(() => Boolean(props.option.enabled))
</script>

<template>
  <div class="flex items-center gap-3 py-3">
    <div class="min-w-0 flex-1">
      <div class="flex items-center gap-2">
        <p class="truncate text-base text-ink-gray-8">{{ option.title }}</p>
        <Badge :label="source" theme="gray" variant="subtle" />
        <Badge v-if="isLive" :label="__('Live')" theme="blue" variant="subtle" />
        <Badge v-if="hidden" :label="__('Hidden at checkout')" theme="gray" variant="subtle" />
      </div>
      <p v-if="price" class="mt-1 truncate text-sm text-ink-gray-5">{{ price }}</p>
      <p v-if="option.delivery_time || option.description" class="mt-1 truncate text-sm text-ink-gray-5">
        {{ option.delivery_time || option.description }}
      </p>
    </div>

    <div class="ms-auto flex shrink-0 items-center gap-2">
      <Button :label="__('Edit')" @click="$emit('edit', option)" />
      <Dropdown
        :options="[
          {
            label: __('Delete'),
            icon: 'lucide-trash-2',
            theme: 'red',
            onClick: () => $emit('delete', option),
          },
        ]"
      >
        <Button icon="lucide-ellipsis" :aria-label="__('More actions for {0}', [option.title])" />
      </Dropdown>
      <Switch
        :model-value="isOn"
        size="sm"
        :disabled="busy"
        @update:model-value="$emit('toggle', $event)"
      />
    </div>
  </div>
</template>
