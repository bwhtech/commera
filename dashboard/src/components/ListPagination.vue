<script setup>
/**
 * A page of rows, and the way to the next one. Long lists are read in pages,
 * not scrolled to the end — and a count is the only way to know how much is
 * behind the screen you are on.
 */
import { computed } from 'vue'
import { Select } from 'frappe-ui'
import ResponsiveButton from './ResponsiveButton.vue'

const props = defineProps({
  page: { type: Number, required: true },
  pageSize: { type: Number, required: true },
  total: { type: Number, required: true },
})

const emit = defineEmits(['update:page', 'update:pageSize'])

const PAGE_SIZES = [10, 20, 50]

const pageCount = computed(() => Math.max(1, Math.ceil(props.total / props.pageSize)))
const first = computed(() => (props.total ? (props.page - 1) * props.pageSize + 1 : 0))
const last = computed(() => Math.min(props.page * props.pageSize, props.total))

function setSize(size) {
  emit('update:pageSize', Number(size))
  emit('update:page', 1)
}
</script>

<template>
  <div v-if="total > PAGE_SIZES[0]" class="mt-3 flex flex-wrap items-center gap-3 border-t border-outline-gray-1 pt-3">
    <p class="text-sm text-ink-gray-6 tabular-nums">{{ __('{0}–{1} of {2}', [first, last, total]) }}</p>

    <div class="ms-auto flex items-center gap-2">
      <Select
        :model-value="String(pageSize)"
        :aria-label="__('Rows per page')"
        size="sm"
        class="w-32"
        :options="PAGE_SIZES.map((size) => ({ label: __('{0} per page', [size]), value: String(size) }))"
        @update:model-value="setSize"
      />
      <ResponsiveButton
        :label="__('Previous')"
        icon="lucide-chevron-left rtl:-scale-x-100"
        :disabled="page <= 1"
        @click="emit('update:page', page - 1)"
      />
      <ResponsiveButton
        :label="__('Next')"
        icon="lucide-chevron-right rtl:-scale-x-100"
        icon-position="right"
        :disabled="page >= pageCount"
        @click="emit('update:page', page + 1)"
      />
    </div>
  </div>
</template>
