<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useMediaQuery, useClipboard } from '@vueuse/core'
import { Badge, Button, Checkbox, Dropdown, Tooltip, toast } from 'frappe-ui'
import { erpnextLink } from '../../data/erpnext'
import { __ } from '../../data/translation'
import FulfilmentItemRow from './FulfilmentItemRow.vue'
import { PACKAGE_STATUS, packageStatusOf, sumLinesUnits, unitsLabel, whenTime } from './fulfilmentView'

/** One package (Delivery Note): its status, tracking strip, items, mid-pack splitting, and actions. */
const props = defineProps({
  currency: { type: String, default: undefined },
  pkg: { type: Object, required: true },
  itemsByDetail: { type: Object, required: true },
  nextPackageNo: { type: Number, default: 2 },
  busyAction: { type: String, default: null },
})

const emit = defineEmits([
  'tracking',
  'hold',
  'release',
  'deliver',
  'not-delivered',
  'label',
  'mark-fulfilled',
  'unpack',
  'cancel-fulfilment',
  'print-packing-slip',
  'split-package',
  'remove-from-package',
])

const isPhone = useMediaQuery('(max-width: 639px)')
const buttonSize = computed(() => (isPhone.value ? 'lg' : 'sm'))
const statusKey = computed(() => packageStatusOf(props.pkg))
const meta = computed(() => PACKAGE_STATUS[statusKey.value] ?? PACKAGE_STATUS.in_progress)
const title = computed(() => __('Package {0}', [props.pkg.no]))
const nextPackageName = computed(() => __('Package {0}', [props.nextPackageNo]))
const headingId = computed(() => `package-${props.pkg.no}-title`)
const pkgUnits = computed(() => sumLinesUnits(props.pkg.lines))

const detail = computed(() => {
  const at = props.pkg.delivered_at || props.pkg.fulfilled_at || props.pkg.created_at
  const parts = [unitsLabel(pkgUnits.value)]
  if (props.pkg.status === 'in_progress' && props.pkg.label_printed_at) parts.push(__('Label printed'))
  parts.push(whenTime(at))
  return parts.join(' · ')
})

const allLinesAddressable = computed(() => (props.pkg.lines ?? []).every((line) => Boolean(line.so_detail)))
const canSplit = computed(
  () => props.pkg.status === 'in_progress' && !props.pkg.held && pkgUnits.value > 1 && allLinesAddressable.value,
)
const splitting = ref(false)
const selectable = computed(() => canSplit.value && splitting.value)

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
  () => [
    props.pkg.status,
    Boolean(props.pkg.held),
    (props.pkg.lines ?? []).map((line) => `${line.so_detail}:${line.qty}`).join(),
  ],
  exitSplit,
)

const pickList = computed(() =>
  Object.entries(picks).map(([so_detail, qty]) => ({ so_detail, qty })),
)
const picked = computed(() => pickList.value.reduce((sum, pick) => sum + pick.qty, 0))
const allPicked = computed(() => picked.value > 0 && picked.value === pkgUnits.value)
const somePicked = computed(() => picked.value > 0 && !allPicked.value)

function toggle(line) {
  if (!line.so_detail) return
  if (picks[line.so_detail]) delete picks[line.so_detail]
  else picks[line.so_detail] = line.qty
}

function step(line, change) {
  if (!line.so_detail) return
  const qty = Math.min(line.qty, (picks[line.so_detail] || 0) + change)
  if (qty <= 0) delete picks[line.so_detail]
  else picks[line.so_detail] = qty
}

function toggleAll() {
  if (picked.value) clearPicks()
  else {
    for (const line of props.pkg.lines ?? []) {
      if (line.so_detail) picks[line.so_detail] = line.qty
    }
  }
}

const splitHint = computed(() => {
  if (!picked.value) return __('Move them to a new package or return them to To ship.')
  if (allPicked.value) return __('Leave at least 1 unit to split, or unpack all back to To ship.')
  return __('Move to {0} or return to To ship.', [nextPackageName.value])
})

const splitSelected = () => emit('split-package', { deliveryNote: props.pkg.id, items: pickList.value })
const removeSelected = () => emit('remove-from-package', { deliveryNote: props.pkg.id, items: pickList.value })

const itemForLine = (line) =>
  props.itemsByDetail[line.so_detail] ?? {
    item_code: line.item_code,
    title: line.item_code,
    rate: line.rate,
    amount: line.amount,
    qty: line.qty,
  }

const menu = computed(() => {
  const pkg = props.pkg
  const id = pkg.id
  const items = []
  if (pkg.held) {
    items.push({ label: __('Release hold'), icon: 'lucide-circle-play', onClick: () => emit('release', id) })
  } else if (pkg.status === 'in_progress') {
    if (canSplit.value && !splitting.value) {
      items.push({ label: __('Split package'), icon: 'lucide-split', onClick: enterSplit })
    }
    items.push({
      label: __('Print packing slip'),
      icon: 'lucide-file-text',
      onClick: () => emit('print-packing-slip', id),
    })
    items.push({ label: __('Put on hold'), icon: 'lucide-circle-pause', onClick: () => emit('hold', id) })
    items.push({
      label: __('Unpack'),
      icon: 'lucide-undo-2',
      onClick: () => emit('unpack', id),
    })
  } else if (pkg.status === 'fulfilled') {
    items.push({
      label: pkg.label_printed_at ? __('Reprint shipping label') : __('Print shipping label'),
      icon: 'lucide-printer',
      onClick: () => emit('label', id),
    })
    items.push({
      label: pkg.tracking ? __('Edit tracking') : __('Add tracking'),
      icon: 'lucide-pencil',
      onClick: () => emit('tracking', id),
    })
    items.push({
      label: __('Print packing slip'),
      icon: 'lucide-file-text',
      onClick: () => emit('print-packing-slip', id),
    })
    items.push({ label: __('Put on hold'), icon: 'lucide-circle-pause', onClick: () => emit('hold', id) })
  } else {
    items.push({
      label: pkg.tracking ? __('Edit tracking') : __('Add tracking'),
      icon: 'lucide-pencil',
      onClick: () => emit('tracking', id),
    })
    items.push({
      label: __('Print packing slip'),
      icon: 'lucide-file-text',
      onClick: () => emit('print-packing-slip', id),
    })
  }

  const groups = [{ group: __('Actions'), hideLabel: true, options: items }]
  groups.push({
    group: 'ERPNext',
    hideLabel: true,
    options: [
      {
        label: __('Open in ERPNext'),
        icon: 'lucide-external-link',
        onClick: () => window.open(erpnextLink('Delivery Note', id), '_blank', 'noopener'),
      },
    ],
  })

  if (pkg.status === 'fulfilled' && !pkg.held) {
    groups.push({
      group: __('Undo'),
      hideLabel: true,
      options: [
        {
          label: __('Cancel shipment'),
          icon: 'lucide-ban',
          theme: 'red',
          onClick: () => emit('cancel-fulfilment', id),
        },
      ],
    })
  }
  if (pkg.status === 'delivered') {
    groups.push({
      group: __('Undo'),
      hideLabel: true,
      options: [
        {
          label: __('Mark as not delivered'),
          icon: 'lucide-circle-dashed',
          theme: 'red',
          onClick: () => emit('not-delivered', id),
        },
      ],
    })
  }
  return groups
})

const { copy } = useClipboard({ legacy: true })
async function copyTracking() {
  await copy(props.pkg.tracking.number)
  toast.success(__('Tracking ID copied'), { duration: 2000 })
}
</script>

<template>
  <section
    class="rounded-5 border bg-surface-base transition-colors"
    :class="splitting ? 'border-outline-gray-4' : 'border-outline-gray-2'"
    :aria-labelledby="headingId"
  >
    <header class="flex min-h-11 items-center gap-2 py-2 pe-2" :class="selectable ? 'ps-3' : 'ps-4'">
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
      <div class="flex min-w-0 flex-1 items-center gap-2.5">
        <h2 :id="headingId" class="shrink-0 text-base font-semibold text-ink-gray-9">{{ title }}</h2>
        <Badge class="shrink-0" :label="meta.label()" :theme="meta.theme" variant="subtle" size="md">
          <template #prefix><span :class="meta.icon" class="size-3" aria-hidden="true" /></template>
        </Badge>
        <span class="min-w-0 truncate text-sm tabular-nums text-ink-gray-5">{{ detail }}</span>
      </div>
      <Dropdown :options="menu" align="end">
        <Button
          variant="ghost"
          icon="lucide-ellipsis"
          :label="__('{0} actions', [title])"
          class="max-sm:relative max-sm:before:absolute max-sm:before:-inset-1"
        />
      </Dropdown>
    </header>

    <div v-if="pkg.held" class="mx-4 mb-3 flex items-start gap-2 rounded-4 bg-surface-red-1 px-3 py-2">
      <span class="lucide-circle-pause mt-0.5 size-4 shrink-0 text-ink-red-6" aria-hidden="true" />
      <p class="min-w-0 text-p-sm text-ink-red-7">
        {{ __('On hold since {0} · {1}', [whenTime(pkg.held.at), pkg.held.reason]) }}<template v-if="pkg.held.note">. {{ pkg.held.note }}</template>
      </p>
    </div>

    <div
      v-if="splitting && pkg.label_printed_at"
      class="mx-4 mb-3 flex items-start gap-2 rounded-4 bg-surface-amber-1 px-3 py-2"
    >
      <span class="lucide-info mt-0.5 size-4 shrink-0 text-ink-amber-6" aria-hidden="true" />
      <p class="min-w-0 text-p-sm text-ink-amber-7">
        {{ __('A shipping label was already printed for this package. Reprint it after changing its items.') }}
      </p>
    </div>

    <div
      v-if="pkg.tracking"
      class="flex items-center gap-2 border-t border-outline-gray-1 bg-surface-gray-1 py-1.5 pe-2 ps-4"
    >
      <span class="lucide-map-pin me-1 size-3.5 shrink-0 text-ink-gray-5" aria-hidden="true" />
      <span class="min-w-0 truncate text-sm text-ink-gray-6">{{ pkg.tracking.courier }}</span>
      <span class="shrink-0 whitespace-nowrap text-sm font-medium tabular-nums text-ink-gray-9">
        {{ pkg.tracking.number }}
      </span>
      <Tooltip :text="__('Copy tracking ID')">
        <Button
          variant="ghost"
          size="sm"
          icon="lucide-copy"
          :label="__('Copy tracking ID')"
          class="!text-ink-gray-5 hover:!text-ink-gray-8"
          @click="copyTracking"
        />
      </Tooltip>
      <span class="flex-1" />
      <a
        v-if="pkg.tracking.url"
        :href="pkg.tracking.url"
        target="_blank"
        rel="noopener"
        class="-me-[3px] inline-flex h-7 shrink-0 items-center gap-1 rounded px-2 text-sm text-ink-gray-8 hover:bg-surface-gray-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      >
        {{ __('Track') }}<span class="lucide-arrow-up-right size-3.5" aria-hidden="true" />
      </a>
    </div>

    <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
      <FulfilmentItemRow
        :currency="currency"
        v-for="(line, index) in pkg.lines"
        :key="line.so_detail || `${line.item_code}-${index}`"
        :item="itemForLine(line)"
        :qty="line.qty"
        :selectable="selectable"
        :picked="picks[line.so_detail] || 0"
        @toggle="toggle(line)"
        @step="step(line, $event)"
      />
    </ul>

    <footer
      v-if="pkg.status !== 'delivered' || pkg.held"
      class="flex flex-col gap-3 rounded-b-5 border-t px-4 py-3 transition-colors sm:min-h-14 sm:flex-row sm:items-center sm:py-2"
      :class="
        splitting
          ? 'z-10 border-outline-gray-2 bg-surface-gray-1 max-sm:sticky max-sm:bottom-0'
          : 'border-outline-gray-1'
      "
      :aria-label="splitting ? __('Selection') : undefined"
    >
      <template v-if="pkg.held">
        <span class="hidden flex-1 sm:block" />
        <Button
          class="w-full max-sm:!text-base sm:w-auto"
          variant="solid"
          theme="gray"
          :size="buttonSize"
          :label="__('Release hold')"
          :loading="busyAction === `release:${pkg.id}`"
          :disabled="Boolean(busyAction && busyAction !== `release:${pkg.id}`)"
          @click="emit('release', pkg.id)"
        />
      </template>

      <template v-else-if="splitting">
        <div class="min-w-0 flex-1">
          <p v-if="picked" class="flex items-baseline justify-between gap-2 text-base text-ink-gray-8 sm:justify-start">
            <span>
              <span class="tabular-nums">{{ picked }}</span> {{ __('of {0} selected', [unitsLabel(pkgUnits)]) }}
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
            {{ __('Select items to move out of {0}', [title]) }}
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
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="outline"
            :size="buttonSize"
            :label="allPicked ? __('Unpack package') : __('Remove from package')"
            :loading="busyAction === `remove:${pkg.id}`"
            :disabled="!picked || Boolean(busyAction && busyAction !== `remove:${pkg.id}`)"
            @click="removeSelected"
          />
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="solid"
            theme="gray"
            :size="buttonSize"
            :label="__('Move to Package {0}', [nextPackageNo])"
            :loading="busyAction === `split:${pkg.id}`"
            :disabled="!somePicked || Boolean(busyAction && busyAction !== `split:${pkg.id}`)"
            @click="splitSelected"
          />
        </div>
      </template>

      <template v-else-if="pkg.status === 'in_progress'">
        <div class="min-w-0 flex-1">
          <Button
            v-if="canSplit"
            class="w-full max-sm:!text-base sm:-ms-2 sm:w-auto"
            variant="ghost"
            :size="buttonSize"
            icon-left="lucide-split"
            :label="__('Split package')"
            :disabled="Boolean(busyAction)"
            @click="enterSplit"
          />
        </div>
        <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="outline"
            :size="buttonSize"
            :label="pkg.label_printed_at ? __('Reprint shipping label') : __('Print shipping label')"
            :disabled="Boolean(busyAction)"
            @click="emit('label', pkg.id)"
          />
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="solid"
            theme="gray"
            :size="buttonSize"
            :label="__('Mark as shipped')"
            :loading="busyAction === `fulfil:${pkg.id}`"
            :disabled="Boolean(busyAction && busyAction !== `fulfil:${pkg.id}`)"
            @click="emit('mark-fulfilled', pkg.id)"
          />
        </div>
      </template>

      <template v-else-if="pkg.status === 'fulfilled'">
        <span class="hidden flex-1 sm:block" />
        <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
          <Button
            v-if="!pkg.tracking"
            class="w-full max-sm:!text-base sm:w-auto"
            variant="outline"
            :size="buttonSize"
            :label="__('Add tracking')"
            :disabled="Boolean(busyAction)"
            @click="emit('tracking', pkg.id)"
          />
          <Button
            class="w-full max-sm:!text-base sm:w-auto"
            variant="solid"
            theme="gray"
            :size="buttonSize"
            :label="__('Mark as delivered')"
            :loading="busyAction === `deliver:${pkg.id}`"
            :disabled="Boolean(busyAction && busyAction !== `deliver:${pkg.id}`)"
            @click="emit('deliver', pkg.id)"
          />
        </div>
      </template>
    </footer>
  </section>
</template>
