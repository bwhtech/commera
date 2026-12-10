<script setup>
import { computed } from 'vue'
import { useMediaQuery, useClipboard } from '@vueuse/core'
import { Badge, Button, Dropdown, Tooltip, toast } from 'frappe-ui'
import { erpnextLink } from '../../data/erpnext'
import { __ } from '../../data/translation'
import FulfilmentItemRow from './FulfilmentItemRow.vue'
import { PACKAGE_STATUS, packageStatusOf, sumLinesUnits, unitsLabel, whenTime } from './fulfilmentView'

/** One package (Delivery Note): its status, tracking strip, items, and available actions. */
const props = defineProps({
  currency: { type: String, default: undefined },
  pkg: { type: Object, required: true },
  itemsByDetail: { type: Object, required: true },
  indentRows: { type: Boolean, default: false },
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
])

const isPhone = useMediaQuery('(max-width: 639px)')
const buttonSize = computed(() => (isPhone.value ? 'lg' : 'sm'))
const statusKey = computed(() => packageStatusOf(props.pkg))
const meta = computed(() => PACKAGE_STATUS[statusKey.value] ?? PACKAGE_STATUS.in_progress)
const title = computed(() => __('Package {0}', [props.pkg.no]))
const headingId = computed(() => `package-${props.pkg.no}-title`)
const pkgUnits = computed(() => sumLinesUnits(props.pkg.lines))

const detail = computed(() => {
  const at = props.pkg.delivered_at || props.pkg.fulfilled_at || props.pkg.created_at
  return `${unitsLabel(pkgUnits.value)} · ${whenTime(at)}`
})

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
    items.push({
      label: __('Print packing slip'),
      icon: 'lucide-file-text',
      onClick: () => emit('print-packing-slip', id),
    })
    items.push({ label: __('Put on hold'), icon: 'lucide-circle-pause', onClick: () => emit('hold', id) })
    items.push({
      label: __('Move back to Unfulfilled'),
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
    if (!pkg.tracking) {
      items.push({ label: __('Mark as delivered'), icon: 'lucide-circle-check', onClick: () => emit('deliver', id) })
    }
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
          label: __('Cancel fulfillment'),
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
  <section class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base" :aria-labelledby="headingId">
    <header class="flex min-h-11 items-center gap-2 py-2 pe-2 ps-4">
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
      v-if="pkg.tracking"
      class="flex items-center gap-2 border-t border-outline-gray-1 bg-surface-gray-1 py-1.5 pe-2"
      :class="indentRows ? 'ps-4 sm:ps-3' : 'ps-4'"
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
        :indent="indentRows"
      />
    </ul>

    <footer
      v-if="pkg.status !== 'delivered' || pkg.held"
      class="grid auto-cols-fr grid-flow-col gap-2 border-t border-outline-gray-1 px-4 py-3 sm:flex sm:h-14 sm:items-center sm:justify-end sm:py-0"
    >
      <template v-if="pkg.held">
        <Button
          class="w-full max-sm:!text-base sm:w-auto"
          :size="buttonSize"
          :label="__('Release hold')"
          :loading="busyAction === `release:${pkg.id}`"
          @click="emit('release', pkg.id)"
        />
      </template>
      <template v-else-if="pkg.status === 'in_progress'">
        <Button
          class="w-full max-sm:!text-base sm:w-auto"
          :size="buttonSize"
          :label="__('Print shipping label')"
          @click="emit('label', pkg.id)"
        />
        <Button
          class="w-full max-sm:!text-base sm:w-auto"
          :size="buttonSize"
          :label="__('Mark as fulfilled')"
          :loading="busyAction === `fulfil:${pkg.id}`"
          @click="emit('mark-fulfilled', pkg.id)"
        />
      </template>
      <template v-else-if="pkg.status === 'fulfilled'">
        <Button
          v-if="!pkg.tracking"
          class="w-full max-sm:!text-base sm:w-auto"
          :size="buttonSize"
          :label="__('Add tracking')"
          @click="emit('tracking', pkg.id)"
        />
        <Button
          v-else
          class="w-full max-sm:!text-base sm:w-auto"
          :size="buttonSize"
          :label="__('Mark as delivered')"
          :loading="busyAction === `deliver:${pkg.id}`"
          @click="emit('deliver', pkg.id)"
        />
      </template>
    </footer>
  </section>
</template>
