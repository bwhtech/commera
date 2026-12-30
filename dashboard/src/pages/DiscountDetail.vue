<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useResizeObserver } from '@vueuse/core'
import { Breadcrumbs, Button, Dropdown, ScrollArea, Skeleton, dialog, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import RecordActivity from '../components/RecordActivity.vue'
import ReportStats from '../components/ReportStats.vue'
import StatusBadge from '../components/StatusBadge.vue'
import AppliesToSection from '../components/discounts/AppliesToSection.vue'
import BuyXGetYSection from '../components/discounts/BuyXGetYSection.vue'
import CodeSection from '../components/discounts/CodeSection.vue'
import DatesSection from '../components/discounts/DatesSection.vue'
import DiscountSummary from '../components/discounts/DiscountSummary.vue'
import DiscountTestCart from '../components/discounts/DiscountTestCart.vue'
import OptionRows from '../components/discounts/OptionRows.vue'
import Reveal from '../components/discounts/Reveal.vue'
import ShippingSection from '../components/discounts/ShippingSection.vue'
import ValueSection from '../components/discounts/ValueSection.vue'
import {
  blankDiscount,
  deleteDiscount,
  discountHeading,
  discountTypeBySlug,
  getDiscount,
  getEditorOptions,
  launchLine,
  listLine,
  offerLine,
  saveDiscount,
  statusKey,
  typeLine,
  validateDiscount,
} from '../data/discounts'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { count, money, moneyIn, shortDate } from '../data/format'
import { __ } from '../data/translation'
import { createSequence } from '../utils/sequence'
import { usePageQuery } from '../utils/pageWidth'
import { revealInPage } from '../utils/revealInPage'
import { useIsMobile } from '../utils/useIsMobile'
import { listRoute } from '../utils/useListQuery'
import { useUnsavedGuard } from '../utils/useUnsavedGuard'

// The server words a discount's own changes, so Frappe's raw field rows stay out.
const DISCOUNT_ACTIVITY = ['comment', 'attachment_log', 'milestone', { version: [] }]

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()

const hasRail = usePageQuery('(min-width: 1280px)')

const discount = ref(null)
const options = ref({ currencies: [], customer_groups: [], campaigns: [], discount_accounts: [], delivery_options: [] })
const loadError = ref(null)
// 'loading' | 'ready' | 'error' | 'saving' | 'toggling'. Save and Activate/Deactivate both write
// through save_discount, one shared request, so either one running shuts the other.
const status = ref('loading')
const busy = computed(() => status.value === 'saving' || status.value === 'toggling')
const triedSaving = ref(false)
const refusedCode = ref(null)
const openRows = ref({})
// The sections decide what to show as they mount, so an undone form is mounted afresh.
const formKey = ref(0)
const form = ref(null)
const activity = ref(null)

const isNew = computed(() => route.name === 'DiscountNew' && !discount.value?.name)
const heading = computed(() => {
  if (isNew.value) return __('New discount')
  return discount.value ? discountHeading(discount.value) : route.params.id
})

// Found while typing once a save was tried, so each message leaves as its field is put right.
const errors = computed(() => {
  if (!discount.value || !triedSaving.value) return {}
  const found = validateDiscount(discount.value, saved.value?.code)
  if (refusedCode.value && refusedCode.value.code === discount.value.code) found.code = refusedCode.value.message
  return found
})

// What the server last said, to tell an edit from a discount merely opened. Taken a tick after the
// sections mount, because some of them fill a default into the record as they do.
const savedSnapshot = ref('')
// Not tied to `status`: edits stay unsaved while a failing Save is in flight.
const isDirty = computed(
  () => Boolean(discount.value) && !['loading', 'error'].includes(status.value) && JSON.stringify(discount.value) !== savedSnapshot.value,
)
async function markSaved() {
  await nextTick()
  savedSnapshot.value = JSON.stringify(discount.value)
}

// Moving from one discount to the next starts a load per move; only the newest may land, so a slow
// answer for the one left behind cannot fill the form of the one now open.
const loads = createSequence()

async function load() {
  const ticket = loads.next()
  status.value = 'loading'
  discount.value = null
  loadError.value = null
  triedSaving.value = false
  refusedCode.value = null
  openRows.value = {}
  const creates = route.name === 'DiscountNew'
  const [choices, found] = await Promise.all([getEditorOptions(), creates ? null : getDiscount(route.params.id)])
  if (!loads.isLatest(ticket)) return
  loadError.value = choices.error ?? found?.error ?? null
  if (loadError.value) {
    status.value = 'error'
    return
  }
  options.value = choices.data
  if (creates) {
    const type = discountTypeBySlug[route.params.type] ?? discountTypeBySlug.products
    discount.value = blankDiscount(type.value, options.value.currency)
  } else {
    discount.value = found.data
  }
  status.value = 'ready'
  await markSaved()
}

watch(
  () => [route.name, route.params.id, route.params.type],
  () => {
    // A create that just saved replaces the url with its own name — already loaded.
    if (route.params.id && route.params.id === discount.value?.name) return
    load()
  },
  { immediate: true },
)

useUnsavedGuard({
  dirty: isDirty,
  title: __('Discard unsaved changes?'),
  message: __('The changes to this discount have not been saved.'),
  confirmLabel: __('Discard changes'),
  skipUpdate: (to) => Boolean(to.params.id && to.params.id === discount.value?.name),
})

const ROW_OF_ERROR = { minimum: 'minimum', customer_groups: 'audience', customers: 'audience', usage_limit: 'limits' }

// Opens the row holding the first problem, then puts the cursor in its field.
async function showFirstError() {
  for (const field of Object.keys(errors.value)) {
    if (ROW_OF_ERROR[field]) openRows.value[ROW_OF_ERROR[field]] = true
  }
  await nextTick()
  goTo(form.value?.querySelector('[aria-invalid="true"]'))
}

function goTo(field) {
  if (!field) return
  field.focus({ preventScroll: true })
  revealInPage(field, 'center')
}

async function save() {
  if (status.value !== 'ready') return
  triedSaving.value = true
  if (Object.keys(errors.value).length) return showFirstError()
  const ticket = loads.current()
  status.value = 'saving'
  try {
    const wasNew = isNew.value
    const { data: saved, error } = await saveDiscount(discount.value)
    if (!loads.isLatest(ticket)) return
    if (error) return showRefusal(error)
    discount.value = saved
    triedSaving.value = false
    await markSaved()
    toast.success(wasNew ? __('Discount created') : __('Saved'))
    activity.value?.reload()
    if (wasNew) router.replace({ name: 'DiscountDetail', params: { id: saved.name } })
  } finally {
    if (loads.isLatest(ticket)) status.value = 'ready'
  }
}

// A code taken by another discount is marked on the code; any other refusal has no field to sit on.
function showRefusal(error) {
  if (error.type !== 'DuplicateEntryError' || discount.value.method !== 'Code') {
    toast.error(errorMessage(error))
    return
  }
  refusedCode.value = { code: discount.value.code, message: errorMessage(error) }
  showFirstError()
}

function discard() {
  discount.value = JSON.parse(savedSnapshot.value)
  triedSaving.value = false
  formKey.value += 1
}

// Codes are made apart from Save, so making some must not read as an unsaved edit.
function onCodesCreated(created) {
  const total = Number(discount.value.generated_codes || 0) + created
  discount.value.generated_codes = total
  savedSnapshot.value = JSON.stringify({ ...JSON.parse(savedSnapshot.value), generated_codes: total })
  activity.value?.reload()
}

// Saves `enabled` alone, so it never publishes edits still waiting for Save.
async function toggleEnabled(enabled) {
  if (status.value !== 'ready') return
  const ticket = loads.current()
  status.value = 'toggling'
  try {
    const { data: saved, error } = await saveDiscount({ name: discount.value.name, enabled: enabled ? 1 : 0 })
    if (!loads.isLatest(ticket)) return
    if (error) {
      toast.error(errorMessage(error))
      return
    }
    const changes = { enabled: saved.enabled, status: saved.status }
    Object.assign(discount.value, changes)
    savedSnapshot.value = JSON.stringify({ ...JSON.parse(savedSnapshot.value), ...changes })
    toast.success(saved.enabled ? __('Discount activated') : __('Discount deactivated'))
    activity.value?.reload()
  } finally {
    if (loads.isLatest(ticket)) status.value = 'ready'
  }
}

function remove() {
  const generatedCodes = Number(saved.value.generated_codes || 0)
  const parts = []
  if (saved.value.status === 'Active') parts.push(__('Shoppers will no longer be able to use it.'))
  if (generatedCodes === 1) parts.push(__('This also permanently deletes 1 unique code.'))
  else if (generatedCodes > 1) parts.push(__('This also permanently deletes all {0} unique codes.', [count(generatedCodes)]))
  parts.push(__("This can't be undone."))
  dialog.danger({
    title: __('Delete {0}?', [heading.value]),
    message: parts.join(' '),
    confirmLabel: __('Delete discount'),
    onConfirm: async () => {
      if (!(await deleteDiscount(discount.value.name))) return
      // Deleted: edits made before it are gone with it, so leaving must not ask about them.
      savedSnapshot.value = JSON.stringify(discount.value)
      toast.success(__('Discount deleted'))
      router.replace(listRoute('/discounts'))
    },
  })
}

const breadcrumbs = computed(() => [{ label: __('Discounts'), route: listRoute('/discounts') }, { label: heading.value }])

const saved = computed(() => (savedSnapshot.value ? JSON.parse(savedSnapshot.value) : null))
const methodLocked = computed(() => !isNew.value && saved.value?.method === 'Code')
const hasValue = computed(() => ['Amount Off Products', 'Amount Off Order'].includes(discount.value?.discount_type))

// Switching an ended or used-up discount off changes nothing for shoppers, so it is not offered first;
// a disabled one has Activate in its notice.
const togglesInHeader = computed(() => !isMobile.value && !isDirty.value && ['Active', 'Scheduled'].includes(discount.value?.status))
const toggleLabel = computed(() => (discount.value?.enabled ? __('Deactivate') : __('Activate')))
const wasUsed = computed(() => Number(discount.value?.performance?.orders) > 0)

const moreActions = computed(() =>
  [
    !togglesInHeader.value && discount.value.status !== 'Disabled' && {
      label: toggleLabel.value,
      icon: discount.value.enabled ? 'lucide-circle-pause' : 'lucide-circle-play',
      disabled: isDirty.value,
      onClick: () => toggleEnabled(!discount.value.enabled),
    },
    {
      label: __('Open in ERPNext'),
      icon: 'lucide-external-link',
      onClick: () => window.open(erpnextLink('Commera Discount', discount.value.name), '_blank', 'noopener'),
    },
    // The server keeps a discount that orders point at, so deleting one is not offered.
    !wasUsed.value && { label: __('Delete discount'), icon: 'lucide-trash-2', theme: 'red', onClick: remove },
  ].filter(Boolean),
)

function changeDates() {
  goTo([...form.value.querySelectorAll('#discount-dates input')].at(-1))
}

async function raiseLimit(field) {
  openRows.value.limits = true
  await nextTick()
  goTo(form.value.querySelector(`#discount-${field}:is(input), #discount-${field} input`))
}

function usedUpNotice({ usage_limit: limit, budget, currency, performance }) {
  const usesGone = Number(limit) > 0 && performance.orders >= Number(limit)
  if (performance.budget_left !== 0) {
    return { text: __("All {0} uses are taken, so shoppers can't use it.", [count(limit)]), action: __('Raise limit'), run: () => raiseLimit('uses') }
  }
  if (usesGone) return { text: __("Its uses and budget are used up, so shoppers can't use it."), action: __('Raise limits'), run: () => raiseLimit('uses') }
  return {
    text: __("The budget of {0} is spent, so shoppers can't use it.", [moneyIn(budget, currency)]),
    action: __('Raise budget'),
    run: () => raiseLimit('budget'),
  }
}

// Why shoppers can't use it now, with the way to put it right.
const notice = computed(() => {
  if (isNew.value || !saved.value) return null
  const { status: state, starts_on: start, ends_on: end } = saved.value
  if (state === 'Disabled') return { text: isDirty.value ? __('Save your changes, then activate it.') : __("Shoppers can't use this discount."), action: __('Activate'), run: () => toggleEnabled(true), writes: true }
  if (state === 'Scheduled') return { text: __('Starts by itself on {0}.', [shortDate(start)]) }
  if (state === 'Expired') return { text: __('Ended on {0}.', [shortDate(end)]), action: __('Change dates'), run: changeDates }
  if (state === 'Used Up') return usedUpNotice(saved.value)
  return null
})

// Holds its words while it closes, after what it said has stopped being true.
const shownNotice = ref(null)
watch(notice, (next) => next && (shownNotice.value = next), { immediate: true })

// Always four, so the strip has no empty cell; sales and the discount given are kept in the store currency.
const stats = computed(() => {
  const { orders, discount_given: given, sales, budget_left: budgetLeft } = discount.value.performance
  const limit = Number(saved.value?.usage_limit)
  const perOrder = (amount) => __('{0} per order', [money(amount / orders)])
  return [
    { label: __('Orders'), value: count(orders), note: limit ? __('of {0} allowed', [count(limit)]) : null },
    { label: __('Sales'), value: money(sales), note: perOrder(sales) },
    { label: __('Discount given'), value: money(given), note: perOrder(given) },
    budgetLeft == null
      ? { label: __('Budget left'), value: __('No limit') }
      : { label: __('Budget left'), value: money(budgetLeft), note: __('of {0}', [moneyIn(saved.value?.budget, saved.value?.currency)]) },
  ]
})

// The bar cuts a long name on a phone, so the page then says it in full.
const phoneTitle = ref(null)
const isTitleCut = ref(false)
useResizeObserver(phoneTitle, ([entry]) => (isTitleCut.value = entry.target.scrollWidth > entry.target.clientWidth))

const isMissing = computed(() => loadError.value?.type === 'DoesNotExistError')
</script>

<template>
  <AppPageHeader :title="heading" :back-to="listRoute('/discounts')">
    <template #title>
      <div class="flex min-w-0 items-center gap-2 overflow-hidden">
        <!-- Its record id means nothing to a merchant, so a name on its way shows as one. -->
        <Skeleton v-if="status === 'loading' && !isNew" class="h-5 w-32 rounded-4" />
        <h1 v-else-if="isMobile" ref="phoneTitle" class="min-w-0 truncate text-lg-semibold text-ink-gray-8">{{ heading }}</h1>
        <Breadcrumbs v-else class="min-w-0" :items="breadcrumbs" />
        <!-- Editing on a phone, Discard and Save need the room. -->
        <StatusBadge v-if="discount?.status && !isNew && !(isMobile && isDirty)" class="shrink-0" :status="statusKey(discount.status)" />
      </div>
    </template>
    <template v-if="discount && status !== 'loading'" #actions>
      <Dropdown v-if="!isNew && !(isMobile && isDirty)" :options="moreActions" align="end">
        <Button class="touch-target" icon="lucide-ellipsis" :label="__('More actions')" />
      </Dropdown>
      <Button v-if="isNew" :label="isMobile ? __('Create') : __('Create discount')" variant="solid" theme="gray" :loading="status === 'saving'" aria-describedby="discount-launch" @click="save" />
      <template v-else-if="isDirty">
        <Button :label="__('Discard changes')" variant="subtle" theme="gray" :disabled="busy" @click="discard" />
        <Button
          :label="__('Save discount')"
          variant="solid"
          theme="gray"
          :loading="status === 'saving'"
          :disabled="status === 'toggling'"
          @click="save"
        />
      </template>
      <Button
        v-else-if="togglesInHeader"
        :label="toggleLabel"
        variant="subtle"
        theme="gray"
        :loading="status === 'toggling'"
        :disabled="status === 'saving'"
        @click="toggleEnabled(!discount.enabled)"
      />
    </template>
  </AppPageHeader>

  <!-- Two panes from 1280px, each with its own scroll; below that the rail's parts follow the form. -->
  <div class="flex min-h-0 flex-1 overflow-hidden">
    <ScrollArea v-scroll-fade class="min-w-0 flex-1">
      <PageBody width="narrow">
        <EmptyState
          v-if="loadError"
          :icon="isMissing ? 'lucide-search-x' : 'lucide-triangle-alert'"
          :title="isMissing ? __('Discount not found') : __('Could not load this discount')"
          :description="isMissing ? __('It may have been deleted.') : errorMessage(loadError)"
        >
          <template #actions>
            <Button v-if="isMissing" :label="__('Back to discounts')" variant="subtle" theme="gray" @click="router.push(listRoute('/discounts'))" />
            <Button v-else :label="__('Try again')" variant="subtle" theme="gray" @click="load()" />
          </template>
        </EmptyState>

        <!-- Shaped like the form it stands for: three cards, then the closed rows. -->
        <div v-else-if="!discount" class="space-y-5" role="status" :aria-label="__('Loading')">
          <div v-for="height in ['h-40', 'h-36', 'h-44', 'h-56']" :key="height" class="rounded-5 border border-outline-gray-1 p-4" :class="height">
            <Skeleton class="h-4 w-32 rounded-4" />
            <Skeleton class="mt-7 h-7 w-full rounded-4" />
            <Skeleton class="mt-3 h-3 w-1/2 rounded-4" />
          </div>
        </div>

        <div v-else :key="formKey" ref="form">
          <!-- Without the rail, the page opens on what the rail would say first. -->
          <div v-if="!hasRail" class="mb-5">
            <p v-if="isMobile && isTitleCut" class="mb-1 break-words text-xl-semibold text-ink-gray-9" dir="auto">{{ heading }}</p>
            <p v-if="isNew && typeLine(discount)" class="text-p-sm text-ink-gray-6">{{ typeLine(discount) }}</p>
            <p class="text-p-base text-ink-gray-8">{{ notice ? offerLine(discount) : listLine(discount) }}</p>
            <p v-if="isNew" id="discount-launch" class="text-p-sm text-ink-gray-7">{{ launchLine(discount) }}</p>
          </div>

          <Reveal :open="Boolean(notice)" gap="below">
            <div class="flex min-h-12 flex-wrap items-center justify-between gap-x-3 gap-y-1 rounded-5 bg-surface-gray-2 py-2 pe-2 ps-4">
              <p class="min-w-40 flex-1 text-p-base text-ink-gray-8">{{ shownNotice?.text }}</p>
              <Button
                v-if="shownNotice?.action"
                :variant="shownNotice.writes ? 'solid' : 'outline'"
                :label="shownNotice.action"
                :loading="shownNotice.writes && status === 'toggling'"
                :disabled="shownNotice.writes && isDirty"
                @click="shownNotice.run"
              />
            </div>
          </Reveal>

          <div class="space-y-5">
          <ReportStats v-if="wasUsed" :stats="stats" wide-from="lg" />

          <CodeSection
            v-model:discount="discount"
            :errors="errors"
            :method-locked="methodLocked"
            :saved-code="saved?.code || ''"
            @codes-created="onCodesCreated"
          />
          <ValueSection
            v-if="hasValue"
            v-model:discount="discount"
            :currencies="options.currencies"
            :company-currency="options.currency"
            :errors="errors"
          />
          <AppliesToSection v-if="discount.discount_type === 'Amount Off Products'" v-model:discount="discount" :errors="errors" />
          <BuyXGetYSection v-if="discount.discount_type === 'Buy X Get Y'" v-model:discount="discount" :errors="errors" />
          <ShippingSection
            v-if="discount.discount_type === 'Free Shipping'"
            v-model:discount="discount"
            :delivery-options="options.delivery_options"
            :errors="errors"
          />
          <DatesSection v-model:discount="discount" :errors="errors" />
          <OptionRows v-model:discount="discount" v-model:open-rows="openRows" :options="options" :errors="errors" />

          <div v-if="!hasRail && (isNew || discount.discount_type !== 'Free Shipping')" class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
            <!-- A saved discount's rules are all on the page just above, so only a new one sums them up. -->
            <DiscountSummary v-if="isNew" :discount="discount" :launch="false" />
            <DiscountTestCart v-if="discount.discount_type !== 'Free Shipping'" :discount="discount" />
          </div>
          </div>
        </div>

        <!-- Outside the form's key, so Discard does not take a half-written comment with it. -->
        <RecordActivity
          v-if="discount?.name"
          ref="activity"
          :key="discount.name"
          class="mt-8"
          doctype="Commera Discount"
          :name="discount.name"
          :visible-types="DISCOUNT_ACTIVITY"
          :empty-label="__('No comments or changes yet.')"
        />
      </PageBody>
    </ScrollArea>

    <aside v-if="hasRail && !loadError" class="flex w-80 shrink-0 flex-col border-s border-outline-gray-1">
      <ScrollArea v-scroll-fade class="min-h-0 flex-1">
        <div v-if="discount" class="divide-y divide-outline-gray-1">
          <DiscountSummary :discount="discount" />
          <DiscountTestCart v-if="discount.discount_type !== 'Free Shipping'" :key="formKey" :discount="discount" />
        </div>
        <div v-else class="space-y-3 px-4 py-4" aria-hidden="true">
          <Skeleton class="h-4 w-24 rounded-4" />
          <Skeleton v-for="width in ['w-48', 'w-40', 'w-56', 'w-44']" :key="width" class="h-3 rounded-4" :class="width" />
        </div>
      </ScrollArea>
    </aside>
  </div>
</template>
