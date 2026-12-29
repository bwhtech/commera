<script setup>
import { computed, ref } from 'vue'
import { Checkbox, Radio, RadioGroup } from 'frappe-ui'
import FormSection from '../FormSection.vue'
import OptionalFieldButton from './OptionalFieldButton.vue'
import Reveal from './Reveal.vue'
import TargetPicker from './TargetPicker.vue'
import { SCOPE_TARGETS } from '../../data/discounts'

const discount = defineModel('discount', { type: Object, required: true })
defineProps({ errors: { type: Object, default: () => ({}) } })

// Another scope's choices stay in the draft, so switching back finds them; a save sends only its own.
const scope = computed(() => SCOPE_TARGETS[discount.value.applies_to])
const showsExclusions = ref(
  Boolean(discount.value.exclude_sale_items) || discount.value.targets.some((row) => row.role === 'Excluded'),
)

function removeExclusions() {
  discount.value.exclude_sale_items = 0
  discount.value.targets = discount.value.targets.filter((row) => row.role !== 'Excluded')
}
</script>

<template>
  <FormSection :title="__('Applies to')">
    <template #actions>
      <OptionalFieldButton
        v-model:open="showsExclusions"
        :add-label="__('Add exclusions')"
        :remove-label="__('Remove exclusions')"
        @remove="removeExclusions"
      />
    </template>

    <div class="space-y-4">
      <RadioGroup v-model="discount.applies_to" :aria-label="__('Applies to')">
        <Radio value="All Products" :label="__('All products')" />
        <Radio value="Specific Products" :label="__('Specific products')" />
        <Radio value="Specific Collections" :label="__('Specific collections')" />
        <Radio value="Specific Brands" :label="__('Specific brands')" />
      </RadioGroup>

      <Reveal :open="Boolean(scope)">
        <TargetPicker
          v-if="scope"
          :key="discount.applies_to"
          v-model="discount.targets"
          role="Applies To"
          :target-type="scope.targetType"
          :label="scope.label"
          :placeholder="scope.placeholder"
          :error="errors.targets"
        />
      </Reveal>

      <Reveal :open="showsExclusions" focus>
        <div class="space-y-4 border-t border-outline-gray-1 pt-4">
          <TargetPicker
            v-model="discount.targets"
            role="Excluded"
            target-type="Item"
            :label="__('Excluded products')"
            :placeholder="__('Search products')"
          />
          <Checkbox v-model="discount.exclude_sale_items" :label="__('Skip items already on sale')" />
        </div>
      </Reveal>
    </div>
  </FormSection>
</template>
