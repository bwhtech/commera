<script setup>
import { computed } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { chargeLabel } from '../../data/deliveryOptions'
import { money } from '../../data/format'
import { __ } from '../../data/translation'

const props = defineProps({
  rows: { type: Array, default: () => [] },
  options: { type: Array, default: () => [] },
})

defineEmits(['edit'])

const optionByName = computed(() => Object.fromEntries(props.options.map((option) => [option.name, option])))

const tableRows = computed(() =>
  props.rows.map((row) => {
    const option = optionByName.value[row.shipping_service]
    return {
      ...row,
      title: option?.title ?? row.shipping_service,
      provider: option?.provider ?? '',
      charge: chargeLabel(row),
    }
  }),
)
</script>

<template>
  <div class="grid grid-cols-[minmax(0,1fr)_auto_auto_auto] items-center gap-x-4" role="table">
    <div class="col-span-full grid grid-cols-subgrid pb-2" role="row">
      <span class="text-p-sm text-ink-gray-5" role="columnheader">{{ __('Service') }}</span>
      <span class="text-end text-p-sm text-ink-gray-5" role="columnheader">{{ __('Order total from') }}</span>
      <span class="text-end text-p-sm text-ink-gray-5" role="columnheader">{{ __('Charge') }}</span>
      <span role="columnheader"><span class="sr-only">{{ __('Edit') }}</span></span>
    </div>

    <div
      v-for="row in tableRows"
      :key="row.name"
      class="col-span-full grid grid-cols-subgrid items-center border-t border-outline-gray-1 py-1.5"
      role="row"
    >
      <div class="flex min-w-0 items-center gap-2" role="cell">
        <span class="truncate text-base text-ink-gray-8">{{ row.title }}</span>
        <Badge v-if="row.provider" :label="row.provider" theme="gray" variant="subtle" size="sm" />
      </div>
      <span class="text-end text-base tabular-nums text-ink-gray-7" role="cell">{{ money(row.from_value) }}</span>
      <span class="text-end text-base tabular-nums text-ink-gray-8" role="cell">{{ row.charge }}</span>
      <div role="cell">
        <Button :label="__('Edit')" variant="ghost" @click="$emit('edit', row)" />
      </div>
    </div>
  </div>
</template>
