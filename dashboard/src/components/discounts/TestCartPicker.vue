<script setup>
import { computed, useId } from 'vue'
import { Combobox } from 'frappe-ui'
import { useTargetSearch } from '../../data/discounts'
import { __ } from '../../data/translation'

defineOptions({ inheritAttrs: false })
const model = defineModel({ type: String, default: null })
const props = defineProps({
  targetType: { type: String, required: true },
  placeholder: { type: String, default: () => __('Search') },
})

const { query, results, optionsWith } = useTargetSearch(() => props.targetType, { sellable: true })
const options = computed(() => optionsWith([model.value]))
const chosenLabel = computed(() => options.value.find((option) => option.value === model.value)?.label)
const labelId = useId()
</script>

<template>
  <!-- The field cuts a long name, so pointing at it shows the rest. -->
  <div :class="$attrs.class" :title="chosenLabel">
    <Combobox
      v-bind="{ ...$attrs, class: 'w-full' }"
      v-model="model"
      v-model:query="query"
      :options="options"
      :filterable="false"
      :loading="results.loading"
      :placeholder="placeholder"
      :aria-describedby="chosenLabel ? labelId : undefined"
    >
      <!-- Two lines, because the size and color that tell variants apart come last. -->
      <template #item-label="{ item }"><span class="line-clamp-2 min-w-0" :title="item.label">{{ item.label }}</span></template>
    </Combobox>
    <!-- Touch has no pointing, so a phone says the full name, size and color included, under the field. -->
    <p v-if="chosenLabel" :id="labelId" class="mt-1 text-balance break-words text-p-sm text-ink-gray-6 sm:hidden">{{ chosenLabel }}</p>
  </div>
</template>
