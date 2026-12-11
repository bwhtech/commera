<script setup>
import { computed } from 'vue'
import { Badge, Button, Dropdown, Switch } from 'frappe-ui'
import { __ } from '../../data/translation'

const props = defineProps({
  option: { type: Object, required: true },
  rowCount: { type: Number, default: 0 },
  busy: { type: Boolean, default: false },
})

defineEmits(['edit', 'delete', 'toggle', 'add-to-rule'])

// No rule row and no live quote: checkout has no price to show for it.
const isHidden = computed(() => !props.rowCount && !props.option.is_live)

const details = computed(() =>
  [props.option.carrier, props.option.delivery_time || props.option.description].filter(Boolean).join(' · '),
)

const usage = computed(() => {
  if (props.rowCount === 1) return __('in 1 rule row')
  if (props.rowCount) return __('in {0} rule rows', [props.rowCount])
  return props.option.is_live ? __('Live price') : ''
})

// Frappe answers 1/0, and reka's Switch misreads a non-boolean start: the first click
// would emit `true` on an option that is already on.
const isOn = computed(() => Boolean(props.option.enabled))
</script>

<template>
  <div class="flex items-center gap-3 py-2.5">
    <div class="min-w-0 flex-1">
      <div class="flex items-center gap-2">
        <p class="truncate text-base text-ink-gray-8">{{ option.title }}</p>
        <Badge v-if="usage" :label="usage" theme="gray" variant="subtle" />
      </div>
      <p v-if="details" class="mt-1 truncate text-sm text-ink-gray-5">{{ details }}</p>
      <p v-if="isHidden" class="mt-1 flex items-center gap-1.5 text-sm text-ink-amber-7">
        <span class="lucide-eye-off size-3.5 shrink-0" aria-hidden="true" />
        {{ __("Not in the rule, shoppers won't see it") }}
      </p>
    </div>

    <div class="ms-auto flex shrink-0 items-center gap-2">
      <Button
        v-if="isHidden"
        :label="__('Add to rule')"
        icon-left="lucide-plus"
        variant="subtle"
        @click="$emit('add-to-rule', option)"
      />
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
        :aria-label="__('Offer {0} at checkout', [option.title])"
        @update:model-value="$emit('toggle', $event)"
      />
    </div>
  </div>
</template>
