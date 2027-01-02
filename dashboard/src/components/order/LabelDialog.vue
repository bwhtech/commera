<script setup>
import { computed, ref } from 'vue'
import { code128 } from './code128'
import { Button, Dialog, TabButtons } from 'frappe-ui'
import { moneyIn } from '../../data/format'
import { __ } from '../../data/translation'
import { webUrl } from '../../utils/webUrl'
import { packageCodAmount, shortOrderName, sumLinesUnits, unitsLabel } from './fulfilmentView'

/** A printable 4 x 6 in or A4 shipping label built from the package and its tracking. */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, required: true },
  pkg: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const money = (amount) => moneyIn(amount, props.order.currency)
const emit = defineEmits(['tracking', 'printed'])

const size = ref('4 × 6 in')
const sizes = [
  { label: __('4 × 6 in'), value: '4 × 6 in' },
  { label: __('A4'), value: 'A4' },
]

const cod = computed(() => packageCodAmount(props.order, props.pkg))
const due = computed(() => cod.value.amount)
const labelUrl = computed(() => webUrl(props.pkg?.label_url))
const carrierMismatch = computed(() => {
  if (!labelUrl.value) return null
  if (props.pkg.carrier_label_mismatch) return props.pkg.carrier_label_mismatch
  if (props.pkg.booked_cod_amount == null) return null
  const booked = Number(props.pkg.booked_cod_amount) || 0
  const expected = props.order.is_cod ? Number(due.value) || 0 : 0
  return Math.abs(booked - expected) > 0.01 ? { booked_cod: booked, expected_cod: expected } : null
})
const carrierMismatchMessage = computed(() => {
  if (!carrierMismatch.value) return ''
  const booked = Number(carrierMismatch.value.booked_cod) || 0
  const expected = Number(carrierMismatch.value.expected_cod) || 0
  if (expected <= 0) {
    return __(
      'This carrier label was booked to collect {0} on delivery, but no cash is due now. Cancel and rebook the shipment before printing.',
      [money(booked)],
    )
  }
  if (booked <= 0) {
    return __(
      'This carrier label was booked as prepaid, but {0} is due on delivery. Cancel and rebook the shipment before printing.',
      [money(expected)],
    )
  }
  return __(
    'This carrier label was booked to collect {0} on delivery, but {1} is now due. Cancel and rebook the shipment before printing.',
    [money(booked), money(expected)],
  )
})
const shipFromLines = computed(() =>
  String(props.order.company_address ?? '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean),
)
const shipToLines = computed(() =>
  String(props.order.shipping_address ?? '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean),
)
const pkgUnits = computed(() => sumLinesUnits(props.pkg?.lines))

const barcode = computed(() => code128(props.pkg?.tracking?.number || props.order.name))
const bars = computed(() => barcode.value.bars)
const barsWidth = computed(() => barcode.value.width)

const labelPreview = ref(null)

function escapeHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function print() {
  if (!props.pkg || props.loading || carrierMismatch.value) return
  const carrierLabel = labelUrl.value
  const html = carrierLabel ? null : buildPrintableLabelHtml()
  const win =
    typeof window !== 'undefined'
      ? window.open('', '_blank', carrierLabel ? undefined : 'width=480,height=680')
      : null
  if (win) win.opener = null
  emit('printed', {
    deliveryNote: props.pkg.id,
    paperSize: size.value,
    revision: props.pkg.revision ?? '',
    complete: (ok) => {
      if (!ok) {
        win?.close?.()
        return
      }
      if (carrierLabel) {
        if (win) win.location.replace(carrierLabel)
        else window.open(carrierLabel, '_blank', 'noopener')
      } else {
        writePrintableLabel(win, html)
      }
    },
  })
}

function writePrintableLabel(win, html) {
  const target = win || window.open('', '_blank', 'width=480,height=680')
  if (target) {
    target.document.open()
    target.document.write(html)
    target.document.close()
  }
}

function buildPrintableLabelHtml() {
  const isThermal = size.value === '4 × 6 in'
  const pageSize = isThermal ? '4in 6in' : 'A4 portrait'
  const boxWidth = isThermal ? '3.7in' : '4in'
  const fromHtml = shipFromLines.value.map((line) => `<div>${escapeHtml(line)}</div>`).join('')
  const toHtml = shipToLines.value.map((line) => `<div>${escapeHtml(line)}</div>`).join('')
  const codBanner =
    props.order.is_cod && due.value > 0
      ? `${cod.value.split ? escapeHtml(__('Split COD order')) + ' · ' : ''}${escapeHtml(__('Cash on delivery'))} · ${escapeHtml(__('collect'))} ${escapeHtml(money(due.value))}`
      : escapeHtml(__('Prepaid · do not collect cash'))
  const barcodeSvg = props.pkg.tracking
    ? `<svg viewBox="0 0 ${barsWidth.value} 20" preserveAspectRatio="none" style="width:100%;height:52px">${bars.value
        .filter((bar) => bar.dark)
        .map((bar) => `<rect x="${bar.x}" y="0" width="${bar.width}" height="20" fill="#111"/>`)
        .join('')}</svg>`
    : ''
  return `<!doctype html><html><head><meta charset="utf-8"><title>${escapeHtml(
    props.order.name,
  )}</title><style>
    @page { size: ${pageSize}; margin: 0.15in; }
    body { font-family: -apple-system, BlinkMacSystemFont, "Inter", sans-serif; color: #111; margin: 0; padding: 12px; }
    .label { width: ${boxWidth}; border: 1.5px solid #111; border-radius: 6px; overflow: hidden; }
    .row { border-bottom: 1px solid #111; padding: 8px 10px; }
    .row:last-child { border-bottom: 0; }
    .muted { color: #555; font-size: 11px; margin-bottom: 2px; }
    .bold { font-weight: 600; }
    .grid { display: grid; grid-template-columns: 1fr 1fr; }
    .grid > div { padding: 6px 10px; }
    .grid > div + div { border-left: 1px solid #111; }
    .center { text-align: center; }
  </style></head><body><div class="label">
    <div class="row" style="display:flex;justify-content:space-between;gap:8px">
      <div><div class="muted">${escapeHtml(__('Ship from'))}</div><div class="bold" style="font-size:12px">${escapeHtml(
        props.order.company_name || '',
      )}</div><div style="font-size:11px;color:#444">${fromHtml}</div></div>
      <div class="bold" style="font-size:12px">${escapeHtml(props.pkg.tracking?.courier || __('Courier'))}</div>
    </div>
    <div class="row"><div class="muted">${escapeHtml(__('Ship to'))}</div><div class="bold" style="font-size:14px">${escapeHtml(
      props.order.customer,
    )}</div><div style="font-size:12px">${toHtml}</div><div style="font-size:12px">${escapeHtml(
      props.order.phone || '',
    )}</div></div>
    <div class="row grid" style="padding:0;font-size:12px">
      <div><div class="muted">${escapeHtml(__('Order'))}</div><div>${escapeHtml(
        shortOrderName(props.order.name),
      )} · ${escapeHtml(__('package {0}', [props.pkg.no]))}</div></div>
      <div><div class="muted">${escapeHtml(__('Contents'))}</div><div>${escapeHtml(unitsLabel(pkgUnits.value))}</div></div>
    </div>
    <div class="row center bold" style="font-size:13px">${codBanner}</div>
    <div class="row center">${barcodeSvg}<div style="font-size:12px;letter-spacing:0.08em;margin-top:4px">${escapeHtml(
      props.pkg.tracking?.number || props.order.name,
    )}</div></div>
  </div><script>window.onload=function(){window.print();}<\/script></body></html>`
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Print shipping label')" size="lg">
    <div v-if="pkg" class="space-y-4">
      <div
        v-if="carrierMismatch"
        role="alert"
        class="flex items-start gap-2 rounded-4 bg-surface-red-1 px-3 py-2"
      >
        <span class="lucide-triangle-alert mt-0.5 size-4 shrink-0 text-ink-red-6" aria-hidden="true" />
        <p class="min-w-0 flex-1 text-p-sm text-ink-red-7">
          {{ carrierMismatchMessage }}
        </p>
      </div>
      <div v-if="!pkg.tracking" class="flex flex-wrap items-center gap-2 rounded-4 bg-surface-amber-1 px-3 py-2">
        <span class="lucide-info size-4 shrink-0 text-ink-amber-6" aria-hidden="true" />
        <p class="min-w-0 flex-1 text-p-sm text-ink-amber-7">
          {{ __('No tracking ID yet. This label prints the order number as text, with no scannable barcode.') }}
        </p>
        <Button
          v-if="pkg.status === 'fulfilled'"
          size="sm"
          variant="outline"
          :label="__('Add tracking')"
          @click="open = false; emit('tracking', pkg.id)"
        />
      </div>

      <p v-if="labelUrl" class="text-center text-p-sm text-ink-gray-6">
        {{ __("Summary preview only. Opening the label loads the carrier's printable file in a new tab.") }}
      </p>

      <div
        ref="labelPreview"
        class="mx-auto w-full max-w-[19rem] rounded-4 border border-outline-gray-4 bg-surface-base text-ink-gray-9 shadow-sm"
      >
        <div class="flex items-start justify-between gap-2 border-b border-outline-gray-4 px-3 py-2">
          <div class="min-w-0">
            <p class="text-xs text-ink-gray-5">{{ __('Ship from') }}</p>
            <p class="text-xs">{{ order.company_name }}</p>
            <p v-for="(line, index) in shipFromLines.slice(0, 2)" :key="index" class="text-xs text-ink-gray-6">
              {{ line }}
            </p>
          </div>
          <p class="shrink-0 text-xs-semibold">{{ pkg.tracking?.courier || __('Courier') }}</p>
        </div>

        <div class="border-b border-outline-gray-4 px-3 py-2">
          <p class="text-xs text-ink-gray-5">{{ __('Ship to') }}</p>
          <p class="text-sm-semibold">{{ order.customer }}</p>
          <p v-for="(line, index) in shipToLines" :key="index" class="text-xs">{{ line }}</p>
          <p v-if="order.phone" class="text-xs tabular-nums">{{ order.phone }}</p>
        </div>

        <div class="grid grid-cols-2 divide-x divide-outline-gray-4 border-b border-outline-gray-4 text-xs">
          <div class="px-3 py-1.5">
            <p class="text-ink-gray-5">{{ __('Order') }}</p>
            <p>{{ shortOrderName(order.name) }} · {{ __('package {0}', [pkg.no]) }}</p>
          </div>
          <div class="px-3 py-1.5">
            <p class="text-ink-gray-5">{{ __('Contents') }}</p>
            <p>{{ unitsLabel(pkgUnits) }}</p>
          </div>
        </div>

        <div class="border-b border-outline-gray-4 px-3 py-1.5 text-center">
          <p v-if="cod.split" class="text-xs">{{ __('Split COD order · collect only this package amount') }}</p>
          <p v-if="order.is_cod && due > 0" class="text-sm-semibold">
            {{ __('Cash on delivery · collect {0}', [money(due)]) }}
          </p>
          <p v-else class="text-sm-semibold">{{ __('Prepaid · do not collect cash') }}</p>
        </div>

        <div class="px-3 py-3 text-center">
          <svg
            v-if="pkg.tracking"
            :viewBox="`0 0 ${barsWidth} 20`"
            preserveAspectRatio="none"
            class="h-12 w-full"
            aria-hidden="true"
          >
            <template v-for="(bar, index) in bars" :key="index">
              <rect v-if="bar.dark" :x="bar.x" y="0" :width="bar.width" height="20" fill="currentColor" />
            </template>
          </svg>
          <div
            v-else
            class="flex h-12 items-center justify-center rounded-4 border border-dashed border-outline-gray-3 text-xs text-ink-gray-5"
          >
            {{ __('Barcode appears with the tracking ID') }}
          </div>
          <p class="mt-1 text-xs tabular-nums tracking-wider">{{ pkg.tracking?.number || order.name }}</p>
        </div>
      </div>

      <div v-if="!labelUrl" class="flex flex-wrap items-center justify-center gap-2">
        <span class="text-sm text-ink-gray-6">{{ __('Paper') }}</span>
        <TabButtons v-model="size" :options="sizes" />
      </div>
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          icon-left="lucide-printer"
          :label="labelUrl ? __('Open carrier label') : __('Print label')"
          :loading="loading"
          :disabled="Boolean(carrierMismatch)"
          @click="print"
        />
      </div>
    </template>
  </Dialog>
</template>
