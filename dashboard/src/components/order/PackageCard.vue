<script setup>
import { computed } from 'vue'
import { useClipboard } from '@vueuse/core'
import { usePageQuery } from '../../utils/pageWidth'
import { Badge, Button, Dropdown, Tooltip, toast } from 'frappe-ui'
import { erpnextLink } from '../../data/erpnext'
import { __ } from '../../data/translation'
import { webUrl } from '../../utils/webUrl'
import FulfilmentItemRow from './FulfilmentItemRow.vue'
import PackageActionFooter from './PackageActionFooter.vue'
import SplitFooter from './SplitFooter.vue'
import SplitSelectCheckbox from './SplitSelectCheckbox.vue'
import { hasSplittableLines, packageStatusMeta, sumLinesUnits, unitsLabel, whenTime } from './fulfilmentView'
import { usePackageSplit } from './usePackageSplit'

/** One package (Delivery Note): its status, tracking strip, items, mid-pack splitting, and actions. */
const props = defineProps({
  currency: { type: String, default: undefined },
  pkg: { type: Object, required: true },
  itemsByDetail: { type: Object, required: true },
  isStorePickup: { type: Boolean, default: false },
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

const isPhone = usePageQuery('(max-width: 639px)')
const buttonSize = computed(() => (isPhone.value ? 'lg' : 'sm'))
const meta = computed(() => packageStatusMeta(props.pkg, props.isStorePickup))
const title = computed(() => __('Package {0}', [props.pkg.no]))
const headingId = computed(() => `package-${props.pkg.no}-title`)
const trackingUrl = computed(() => webUrl(props.pkg.tracking?.url))
const pkgUnits = computed(() => sumLinesUnits(props.pkg.lines))

const detail = computed(() => {
  const at = props.pkg.delivered_at || props.pkg.fulfilled_at || props.pkg.created_at
  const parts = [unitsLabel(pkgUnits.value)]
  if (props.pkg.status === 'in_progress' && props.pkg.label_printed_at) parts.push(__('Label printed'))
  parts.push(whenTime(at))
  return parts.join(' · ')
})

const lineKey = (line) => line.dn_detail || line.so_detail
const allLinesAddressable = computed(() => (props.pkg.lines ?? []).every((line) => Boolean(lineKey(line))))
const canSplit = computed(
  () =>
    props.pkg.status === 'in_progress' &&
    !props.pkg.held &&
    hasSplittableLines(props.pkg.lines) &&
    allLinesAddressable.value,
)

const {
  splitting,
  selectable,
  picks,
  pickList,
  picked,
  allPicked,
  somePicked,
  clearPicks,
  enterSplit,
  exitSplit,
  toggle,
  step,
  toggleAll,
} = usePackageSplit(
  computed(() => props.pkg.lines ?? []),
  canSplit,
  [
    () => props.pkg.status,
    () => Boolean(props.pkg.held),
    () => (props.pkg.lines ?? []).map((line) => `${lineKey(line)}:${line.qty}`).join(','),
  ],
  'dn_detail',
)

const splitHint = computed(() => {
  if (props.isStorePickup) {
    if (!picked.value) return __('Move them to a new package or return them to To prepare.')
    if (allPicked.value) return __('Leave at least 1 unit to split, or unpack all back to To prepare.')
    return __('Move to a new package or return to To prepare.')
  }
  if (!picked.value) return __('Move them to a new package or return them to To ship.')
  if (allPicked.value) return __('Leave at least 1 unit to split, or unpack all back to To ship.')
  return __('Move to a new package or return to To ship.')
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
  const packingSlip = { label: __('Print packing slip'), icon: 'lucide-file-text', onClick: () => emit('print-packing-slip', id) }
  const putOnHold = { label: __('Put on hold'), icon: 'lucide-circle-pause', onClick: () => emit('hold', id) }
  const editTracking = { label: pkg.tracking ? __('Edit tracking') : __('Add tracking'), icon: 'lucide-pencil', onClick: () => emit('tracking', id) }
  const trackingActions = props.isStorePickup && !pkg.tracking ? [] : [editTracking]

  let items
  if (pkg.held) {
    items = [{ label: __('Release hold'), icon: 'lucide-circle-play', onClick: () => emit('release', id) }]
  } else if (pkg.status === 'in_progress') {
    items = [
      ...(canSplit.value && !splitting.value ? [{ label: __('Split package'), icon: 'lucide-split', onClick: enterSplit }] : []),
      packingSlip,
      putOnHold,
      { label: __('Unpack package'), icon: 'lucide-undo-2', onClick: () => emit('unpack', id) },
    ]
  } else if (pkg.status === 'fulfilled') {
    items = [
      ...(props.isStorePickup
        ? []
        : [{ label: pkg.label_printed_at ? __('Reprint shipping label') : __('Print shipping label'), icon: 'lucide-printer', onClick: () => emit('label', id) }]),
      ...trackingActions,
      packingSlip,
      putOnHold,
    ]
  } else {
    items = [...trackingActions, packingSlip]
  }

  const groups = [
    { group: __('Actions'), hideLabel: true, options: items },
    {
      group: 'ERPNext',
      hideLabel: true,
      options: [
        {
          label: __('Open in ERPNext'),
          icon: 'lucide-external-link',
          onClick: () => window.open(erpnextLink('Delivery Note', id), '_blank', 'noopener'),
        },
      ],
    },
  ]

  const undoAction =
    pkg.status === 'fulfilled' && !pkg.held
      ? { label: props.isStorePickup ? __('Mark as not ready') : __('Cancel shipment'), icon: 'lucide-ban', theme: 'red', onClick: () => emit('cancel-fulfilment', id) }
      : pkg.status === 'delivered'
        ? { label: props.isStorePickup ? __('Mark as not picked up') : __('Mark as not delivered'), icon: 'lucide-circle-dashed', theme: 'red', onClick: () => emit('not-delivered', id) }
        : null
  if (undoAction) groups.push({ group: __('Undo'), hideLabel: true, options: [undoAction] })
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
      <SplitSelectCheckbox
        v-if="selectable"
        :all-picked="allPicked"
        :some-picked="somePicked"
        @clear="clearPicks"
        @toggle-all="toggleAll"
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
      class="group flex items-center gap-2 border-t border-outline-gray-1 bg-surface-gray-1 py-1.5 pe-2 ps-4"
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
          class="!text-ink-gray-5 transition-opacity duration-150 hover:!text-ink-gray-8 can-hover:opacity-0 can-hover:group-hover:opacity-100 can-hover:group-focus-within:opacity-100"
          @click="copyTracking"
        />
      </Tooltip>
      <span class="flex-1" />
      <a
        v-if="trackingUrl"
        :href="trackingUrl"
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
        :key="lineKey(line) || `${line.item_code}-${index}`"
        :item="itemForLine(line)"
        :qty="line.qty"
        :selectable="selectable"
        :picked="picks[lineKey(line)] || 0"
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

      <SplitFooter
        v-else-if="splitting"
        :picked="picked"
        :total-units="pkgUnits"
        :empty-title="__('Select items to move out of {0}', [title])"
        :hint="splitHint"
        :button-size="buttonSize"
        :busy="Boolean(busyAction)"
        @clear="clearPicks"
        @cancel="exitSplit"
      >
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
          :label="__('Move to new package')"
          :loading="busyAction === `split:${pkg.id}`"
          :disabled="!somePicked || Boolean(busyAction && busyAction !== `split:${pkg.id}`)"
          @click="splitSelected"
        />
      </SplitFooter>

      <PackageActionFooter
        v-else-if="pkg.status === 'in_progress'"
        :can-split="canSplit"
        :split-label="__('Split package')"
        :button-size="buttonSize"
        :busy="Boolean(busyAction)"
        @split="enterSplit"
      >
        <Button
          v-if="!isStorePickup"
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
          :label="isStorePickup ? __('Mark as ready for pickup') : __('Ship package {0}', [pkg.no])"
          :loading="busyAction === `fulfil:${pkg.id}`"
          :disabled="Boolean(busyAction && busyAction !== `fulfil:${pkg.id}`)"
          @click="emit('mark-fulfilled', pkg.id)"
        />
      </PackageActionFooter>

      <template v-else-if="pkg.status === 'fulfilled'">
        <span class="hidden flex-1 sm:block" />
        <div class="flex flex-col-reverse gap-2 sm:shrink-0 sm:flex-row">
          <Button
            v-if="!pkg.tracking && !isStorePickup"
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
            :label="isStorePickup ? __('Mark as picked up') : __('Mark as delivered')"
            :loading="busyAction === `deliver:${pkg.id}`"
            :disabled="Boolean(busyAction && busyAction !== `deliver:${pkg.id}`)"
            @click="emit('deliver', pkg.id)"
          />
        </div>
      </template>
    </footer>
  </section>
</template>
