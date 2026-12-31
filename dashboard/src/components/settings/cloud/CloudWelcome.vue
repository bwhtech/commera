<script setup>
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import CloudFeatures from './CloudFeatures.vue'
import { describeWelcome } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'

const props = defineProps({
  connection: { type: Object, required: true },
  error: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  // Rests the pictures, for a merchant who left this page or came back to it.
  isStill: { type: Boolean, default: false },
})

defineEmits(['connect'])

const copy = computed(() => describeWelcome(props.connection))
const hasError = computed(() => Boolean(props.error) && !props.loading)
const title = computed(() => {
  if (props.loading) return __('Connecting your store…')
  return hasError.value ? __('Could not connect your store') : copy.value.title
})
</script>

<template>
  <section data-cloud-focus class="cloud-arrive [container-type:inline-size] rounded-7 border border-outline-gray-2 p-5">
    <!-- A store that moved has used the services, so it gets the way back only. -->
    <CloudFeatures v-if="!copy.hasMoved" class="mb-5 border-b border-outline-gray-1 pb-5" :is-still="isStill" />

    <div class="offer">
      <div class="min-w-0">
        <h3 class="text-balance text-base font-semibold text-ink-gray-9">{{ title }}</h3>
        <!-- One cell for all three texts: the button stays where it is when one takes the place of another. -->
        <div class="mt-1 grid text-pretty text-base leading-5 [overflow-wrap:anywhere] [&>*]:[grid-area:1/1]">
          <p class="text-ink-gray-6" :class="{ invisible: hasError || loading }">{{ copy.description }}</p>
          <p v-if="loading" class="text-ink-gray-6">{{ __('This can take a few seconds.') }}</p>
          <div role="alert" class="text-ink-red-7">
            <!-- The key puts it in again after each try, so a screen reader reads the same refusal twice. -->
            <p v-if="error" :key="loading" :class="{ invisible: loading }"><bdi>{{ error }}</bdi></p>
          </div>
        </div>
        <p role="status" class="sr-only">{{ loading ? __('Connecting your store…') : '' }}</p>
      </div>
      <!-- With an icon the spinner takes its place, so the button keeps its width while it waits. -->
      <Button
        v-if="connection.can_manage"
        class="offer-action"
        variant="solid"
        size="md"
        :icon-left="error ? 'lucide-refresh-cw' : copy.icon"
        :label="error ? __('Try again') : copy.action"
        :loading="loading"
        @click="$emit('connect')"
      />
    </div>
  </section>
</template>

<style scoped>
.offer {
  @apply flex flex-col gap-4;
}

.offer-action {
  @apply h-11 shrink-0 scroll-mb-10;
}

@container (min-width: 24rem) {
  .offer {
    @apply flex-row items-center justify-between gap-6;
  }

  @media (pointer: fine) {
    .offer-action {
      @apply h-8;
    }
  }
}
</style>
