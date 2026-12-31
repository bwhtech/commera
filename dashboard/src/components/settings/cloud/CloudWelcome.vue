<script setup>
import { computed } from 'vue'
import { Button } from 'frappe-ui'
import commeraLogo from '../../../assets/commera.svg'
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
      description: __('It was connected as {0}. Connect it again to keep using Commera Cloud.', [
        props.connection.linked_site,
      ]),
      action: __('Connect again'),
    }
  }
  return {
    title: __('Get order alerts on your phone'),
    description: __('Connect your store with your email to start on the Free plan. We review each new team before its services start.'),
    action: __('Continue with email'),
  }
})
</script>

<template>
  <section class="rounded-7 border border-outline-gray-1 bg-surface-gray-1 p-5 sm:p-6">
    <img :src="commeraLogo" alt="" class="size-10" />
    <h3 class="mt-4 text-balance text-xl font-semibold text-ink-gray-9">{{ copy.title }}</h3>
    <p class="mt-1.5 max-w-md text-pretty text-base leading-5 text-ink-gray-6">{{ copy.description }}</p>

    <Button
      v-if="connection.can_manage"
      class="mt-5 touch-manipulation max-sm:h-11 max-sm:w-full"
      variant="solid"
      size="md"
      :label="copy.action"
      :loading="loading"
      @click="$emit('connect')"
    />
    <p v-else class="mt-5 text-base text-ink-gray-7">{{ __('Ask a System Manager to connect this store.') }}</p>
  </section>
</template>
