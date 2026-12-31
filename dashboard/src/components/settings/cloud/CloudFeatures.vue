<script setup>
import { Badge } from 'frappe-ui'
import CloudNotificationStack from './CloudNotificationStack.vue'
import { FEATURES } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'

defineProps({
  isStill: { type: Boolean, default: false },
})
</script>

<template>
  <!-- The layout follows the card and not the screen: beside the settings menu, a tablet has room for a list only. -->
  <ul class="features">
    <li v-for="feature in FEATURES" :key="feature.key" class="feature" :class="`is-${feature.key}`">
      <CloudNotificationStack v-if="feature.key === 'push'" class="feature-picture" :is-still="isStill" aria-hidden="true" />
      <div v-else class="feature-picture" aria-hidden="true">
        <p v-if="feature.key === 'whatsapp_messages'" class="bubble-out">
          {{ __('Your order is on its way.') }}
          <span class="lucide-check-check inline-block size-3.5 align-text-bottom text-ink-blue-7" />
        </p>
        <p v-else class="bubble-in">{{ __('{0} is your sign-in code.', ['482193']) }}</p>
      </div>

      <div class="min-w-0">
        <div class="feature-title">
          <h3 class="text-base font-medium text-ink-gray-9">{{ feature.label }}</h3>
          <Badge v-if="feature.comingSoon" :label="__('Coming soon')" />
          <Badge v-else theme="green" :label="__('Available now')" />
        </div>
        <p class="feature-description">{{ feature.description }}</p>
      </div>
    </li>
  </ul>
</template>

<style scoped>
.features {
  @apply grid gap-4;
}

.feature {
  @apply flex flex-col gap-3;
}

.feature-picture {
  @apply hidden flex-col justify-center rounded-5 bg-surface-gray-2 p-3 text-xs leading-4;
}

.feature-title {
  @apply flex flex-wrap items-center gap-x-2 gap-y-1;
}

.feature-description {
  @apply mt-1 text-pretty text-base leading-5 text-ink-gray-6;
}

/* A list has room for one picture, over the service that works today, where the button stays in the first screen. */
@media (min-height: 760px) {
  .is-push .feature-picture {
    @apply flex h-[5.25rem];
  }
}

/* Less height is enough on a phone, where the settings fill the screen, and where the button sits beside its text. */
@container (min-width: 17.5rem) {
  @media (max-width: 639.98px) and (min-height: 660px) {
    .is-push .feature-picture {
      @apply flex h-[5.25rem];
    }
  }
}

@container (min-width: 24rem) {
  @media (min-height: 660px) {
    .is-push .feature-picture {
      @apply flex h-[5.25rem];
    }
  }
}

@container (min-width: 30rem) {
  .features {
    @apply grid-cols-3;
  }

  .feature .feature-picture {
    @apply flex h-28;
  }

  .feature-title {
    @apply flex-col items-start;
  }

  .feature-description {
    @apply mt-2;
  }
}

.bubble-in,
.bubble-out {
  @apply max-w-[90%] rounded-5 px-2.5 py-1.5 text-ink-gray-9 shadow-sm;
}

.bubble-in {
  @apply self-start rounded-es-1 bg-surface-elevation-3;
}

.bubble-out {
  @apply self-end rounded-ee-1 bg-surface-green-3;
}
</style>
