<script setup>
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import CloudFeatures from './CloudFeatures.vue'
import { isolate } from '../../../data/cloudPlan'
import { __ } from '../../../data/translation'

const props = defineProps({
  connection: { type: Object, required: true },
  loading: { type: Boolean, default: false },
})

defineEmits(['connect'])

// A linked site that is not connected answers to a new address since it linked.
const hasMoved = computed(() => Boolean(props.connection.linked_site))

const copy = computed(() => {
  if (props.connection.on_frappe_cloud) {
    return {
      title: __('Connecting your store'),
      description: __('Frappe Cloud stores connect on their own, usually within an hour. You can also connect now.'),
      action: __('Connect now'),
    }
  }
  if (hasMoved.value) {
    return {
      title: __('Your store has a new address'),
      description: __('It was connected as {0}. Connect it again to keep getting order alerts.', [
        isolate(props.connection.linked_site),
      ]),
      action: __('Connect again'),
    }
  }
  return {
    title: __('Start on the Free plan'),
    description: __('All you need is your email. We review each new business before its services start.'),
    action: __('Continue with email'),
  }
})
</script>

<template>
  <section data-cloud-focus class="cloud-arrive rounded-7 border border-outline-gray-2 p-5">
    <CloudFeatures v-if="!hasMoved" class="mb-5 border-b border-outline-gray-1 pb-5" />

    <div class="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between sm:gap-6">
      <div class="min-w-0">
        <h3 class="text-balance text-lg font-semibold text-ink-gray-9">{{ copy.title }}</h3>
        <p class="mt-1 text-pretty text-base leading-5 text-ink-gray-6 [overflow-wrap:anywhere]">{{ copy.description }}</p>
        <p v-if="!connection.can_manage" class="mt-3 text-base text-ink-gray-8">
          {{ __('Ask a System Manager to connect this store.') }}
        </p>
      </div>
      <Button
        v-if="connection.can_manage"
        class="shrink-0 max-sm:h-11"
        variant="solid"
        size="md"
        :label="copy.action"
        :loading="loading"
        @click="$emit('connect')"
      />
    </div>
  </section>
</template>
