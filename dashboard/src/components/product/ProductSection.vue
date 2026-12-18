<script setup>
import FormSection from '../FormSection.vue'

defineProps({
  title: { type: String, default: '' },
  hint: { type: String, default: '' },
})
</script>

<!-- Delegates to the shared FormSection frame so product and storefront detail cards stay identical. -->
<template>
  <FormSection :title="title" :hint="hint">
    <template v-if="$slots.actions" #actions>
      <slot name="actions" />
    </template>
    <slot />
  </FormSection>
</template>
