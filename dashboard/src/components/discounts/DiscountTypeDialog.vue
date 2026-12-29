<script setup>
import { useRouter } from 'vue-router'
import DialogShell from '../DialogShell.vue'
import { DISCOUNT_TYPES } from '../../data/discounts'

const open = defineModel('open', { type: Boolean, default: false })
const router = useRouter()

function choose(slug) {
  open.value = false
  router.push({ name: 'DiscountNew', params: { type: slug } })
}
</script>

<template>
  <DialogShell v-model:open="open" :title="__('Create discount')" size="md" close-button="always" focus-body>
    <div class="-mx-2 space-y-1">
      <button
        v-for="type in DISCOUNT_TYPES"
        :key="type.slug"
        type="button"
        class="flex min-h-16 w-full items-center gap-3 rounded-4 px-2 py-2 text-start transition-colors duration-150 motion-reduce:transition-none active:bg-surface-gray-3 can-hover:hover:bg-surface-gray-2"
        @click="choose(type.slug)"
      >
        <span class="grid size-9 shrink-0 place-items-center rounded-4 bg-surface-gray-2 text-ink-gray-7">
          <span :class="[type.icon, 'size-4']" aria-hidden="true" />
        </span>
        <span class="min-w-0 flex-1">
          <span class="block text-base-medium text-ink-gray-8">{{ type.label }}</span>
          <span class="mt-0.5 block text-p-sm text-ink-gray-6">{{ type.description }}</span>
        </span>
        <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
      </button>
    </div>
  </DialogShell>
</template>
