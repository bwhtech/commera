<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { Button, Checkbox, Dropdown } from 'frappe-ui'
import { __ } from '../../data/translation'
import FulfilmentItemRow from './FulfilmentItemRow.vue'
import { sumLinesUnits, unitsLabel } from './fulfilmentView'

/**
 * Items not yet in any package. Start packing or mark shipped at once, or enter split mode.
 */
const props = defineProps({
  currency: { type: String, default: undefined },
  lines: { type: Array, required: true },
  itemsByDetail: { type: Object, required: true },
  packages: { type: Array, default: () => [] },
  canAct: { type: Boolean, default: true },
  confirmationPending: { type: Boolean, default: false },
  busyAction: { type: String, default: null },
})

const emit = defineEmits(['mark-processing', 'fulfil-now', 'add-to-package', 'print-packing-slip'])

const isPhone = useMediaQuery('(max-width: 639px)')
const buttonSize = computed(() => (isPhone.value ? 'lg' : 'sm'))
const count = computed(() => sumLinesUnits(props.lines))
const canSplit = computed(() => props.canAct && count.value > 1)
const splitting = ref(false)
const selectable = computed(() => canSplit.value && splitting.value)
const packing = computed(() => props.packages.filter((pkg) => pkg.status === 'in_progress' && !pkg.held))
const nextNo = computed(() => props.packages.length + 1)
const nextName = computed(() => __('Package {0}', [nextNo.value]))

const picks = reactive({})
const clearPicks = () => {
  for (const key of Object.keys(picks)) delete picks[key]
}
const enterSplit = () => {
  clearPicks()
  splitting.value = true
}
const exitSplit = () => {
  clearPicks()
  splitting.value = false
}

watch(
  () => props.lines.map((line) => `${line.so_detail}:${line.qty}`).join(),
  exitSplit,
)
watch(canSplit, (ok) => {
  if (!ok) exitSplit()
})

const pickList = computed(() =>
  Object.entries(picks).map(([so_detail, qty]) => ({ so_detail, qty })),
)
const picked = computed(() => pickList.value.reduce((sum, pick) => sum + pick.qty, 0))
const remaining = computed(() => Math.max(count.value - picked.value, 0))
const allPicked = computed(() => picked.value > 0 && picked.value === count.value)
const somePicked = computed(() => picked.value > 0 && !allPicked.value)

function toggle(line) {
  if (picks[line.so_detail]) delete picks[line.so_detail]
  else picks[line.so_detail] = line.qty
}

function step(line, change) {
  const qty = Math.min(line.qty, (picks[line.so_detail] || 0) + change)
  if (qty <= 0) delete picks[line.so_detail]
  else picks[line.so_detail] = qty
}

function toggleAll() {
  if (picked.value) clearPicks()
  else {
    for (const line of props.lines) picks[line.so_detail] = line.qty
  }
}

const target = () => (splitting.value && somePicked.value ? pickList.value : null)
const markProcessing = () => emit('mark-processing', target())
const fulfilNow = () => emit('fulfil-now', target())
const addTo = (id) => emit('add-to-package', { deliveryNote: id, items: target() })

const addMenu = computed(() =>
  packing.value.map((pkg) => ({
    label: __('Add to Package {0}', [pkg.no]),
    icon: 'lucide-package-plus',
    onClick: () => addTo(pkg.id),
  })),
)

const menu = computed(() => [
  ...(canSplit.value && !splitting.value
    ? [{ label: __('Split into packages'), icon: 'lucide-split', onClick: enterSplit }]
    : []),
  { label: __('Print packing slip'), icon: 'lucide-file-text', onClick: () => emit('print-packing-slip') },
  ...(props.canAct ? addMenu.value : []),
])

const splitHint = computed(() => {
  if (!picked.value) return __('Pick the items or quantities to pack together.')
  if (allPicked.value) return __('Becomes {0}.', [nextName.value])
  return remaining.value === 1
    ? __('Becomes {0}. 1 unit stays in To ship.', [nextName.value])
    : __('Becomes {0}. {1} units stay in To ship.', [nextName.value, remaining.value])
})
</script>

<template>
  <section
    class="rounded-5 border bg-surface-base transition-colors"
    :class="splitting ? 'border-outline-gray-4' : 'border-outline-gray-2'"
    aria-labelledby="unfulfilled-title"
  >
    <header class="flex min-h-11 items-center gap-2.5 py-2 pe-2 ps-3" :class="{ 'ps-4': !selectable }">
      <button
        v-if="selectable && somePicked"
        type="button"
        class="flex size-3.5 shrink-0 items-center justify-center rounded-[4px] bg-gray-900 text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
        role="checkbox"
        aria-checked="mixed"
        :aria-label="__('Clear selection')"
        @click="clearPicks"
      >
        <span class="lucide-minus size-2.5" aria-hidden="true" />
      </button>
      <Checkbox
        v-else-if="selectable"
        :model-value="allPicked"
        :aria-label="allPicked ? __('Clear selection') : __('Select all items')"
        @update:model-value="toggleAll"
      />
      <h2 id="unfulfilled-title" class="text-base font-semibold text-ink-gray-9">{{ __('To ship') }}</h2>
      <span class="text-sm tabular-nums text-ink-gray-5">{{ unitsLabel(count) }}</span>
      <span class="flex-1" />
      <Dropdown :options="menu" align="end">
        <Button
          variant="ghost"
          icon="lucide-ellipsis"
          :label="__('Items to ship actions')"
          class="max-sm:relative max-sm:before:absolute max-sm:before:-inset-1"
        />
      </Dropdown>
    </header>

    <TransitionGroup
      tag="ul"
      class="divide-y divide-outline-gray-1 border-t border-outline-gray-1"
      leave-active-class="transition duration-200 ease-in"
      leave-to-class="opacity-0"
    >
      <FulfilmentItemRow
        :currency="currency"
        v-for="line in lines"
        :key="line.so_detail"
        :item="itemsByDetail[line.so_detail]"
        :qty="line.qty"
        :selectable="selectable"
        :picked="picks[line.so_detail] || 0"
        show-discounts
        @toggle="toggle(line)"
        @step="step(line, $event)"
      />
    </TransitionGroup>

    <footer
      v-if="canAct || confirmationPending"
      class="flex flex-col gap-3 rounded-b-5 border-t px-4 py-3 transition-colors sm:min-h-14 sm:flex-row sm:items-center sm:py-2"
      :class="
        splitting
          ? 'z-10 border-outline-gray-2 bg-surface-gray-1 max-sm:sticky max-sm:bottom-0'
          : 'border-outline-gray-1'
      "
      :aria-label="splitting ? __('Selection') : undefined"
    >
      <template v-if="confirmationPending">
        <p class="text-sm text-ink-gray-6">{{ __('Confirm this order before packing or shipping items.') }}</p>
      </template>

      <template v-else-if="splitting">
        <div class="min-w-0 flex-1">
          <p v-if="picked" class="flex items-baseline justify-between gap-2 text-base text-ink-gray-8 sm:justify-start">
            <span>
              <span class="tabular-nums">{{ picked }}</span> {{ __('of {0} selected', [unitsLabel(count)]) }}
            </span>
            <button
              type="button"
              class="-m-2 rounded p-2 text-sm text-ink-gray-6 underline decoration-outline-gray-3 underline-offset-2 hover:text-ink-gray-9 hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 sm:m-0 sm:p-0"
              @click="clearPicks"
            >
              {{ __('Clear') }}
            </button>
          </p>
          <p v-else class="text-base font-medium text-ink-gray-8">
            {{ __('Select items for {0}', [nextName]) }}
          </p>
          <p class="text-sm text-ink-gray-6">{{ splitHint }}</p>
        </div>
        <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="ghost"
            :size="buttonSize"
            :label="__('Cancel')"
            :disabled="Boolean(busyAction)"
            @click="exitSplit"
          />
          <Dropdown v-if="picked && addMenu.length" :options="addMenu" align="end">
            <Button
              class="w-full max-sm:!text-base sm:w-auto"
              variant="outline"
              :size="buttonSize"
              icon-right="lucide-chevron-down"
              :label="__('Add to package')"
              :loading="busyAction === 'add_to_package'"
              :disabled="Boolean(busyAction && busyAction !== 'add_to_package')"
            />
          </Dropdown>
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="outline"
            :size="buttonSize"
            :label="__('Ship selected')"
            :loading="busyAction === 'fulfil_items'"
            :disabled="!picked || Boolean(busyAction && busyAction !== 'fulfil_items')"
            @click="fulfilNow"
          />
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="solid"
            theme="gray"
            :size="buttonSize"
            :label="__('Pack selected')"
            :loading="busyAction === 'mark_processing'"
            :disabled="!picked || Boolean(busyAction && busyAction !== 'mark_processing')"
            @click="markProcessing"
          />
        </div>
      </template>

      <template v-else>
        <div class="min-w-0 flex-1">
          <Button
            v-if="canSplit"
            class="w-full max-sm:!text-base sm:-ms-2 sm:w-auto"
            variant="ghost"
            :size="buttonSize"
            icon-left="lucide-split"
            :label="__('Split into packages')"
            :disabled="Boolean(busyAction)"
            @click="enterSplit"
          />
        </div>
        <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="outline"
            :size="buttonSize"
            :label="__('Mark as shipped')"
            :loading="busyAction === 'fulfil_items'"
            :disabled="Boolean(busyAction && busyAction !== 'fulfil_items')"
            @click="fulfilNow"
          />
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="solid"
            theme="gray"
            :size="buttonSize"
            :label="__('Start packing')"
            :loading="busyAction === 'mark_processing'"
            :disabled="Boolean(busyAction && busyAction !== 'mark_processing')"
            @click="markProcessing"
          />
        </div>
      </template>
    </footer>
  </section>
</template>
