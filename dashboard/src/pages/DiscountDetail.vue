<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { useEventListener } from '@vueuse/core'
import { Breadcrumbs, Button, Dropdown, LoadingText, TabList, TabPanel, TabTrigger, Tabs, dialog, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import StatusBadge from '../components/StatusBadge.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import CodeSection from '../components/discounts/CodeSection.vue'
import ValueSection from '../components/discounts/ValueSection.vue'
import AppliesToSection from '../components/discounts/AppliesToSection.vue'
import BuyXGetYSection from '../components/discounts/BuyXGetYSection.vue'
import ShippingSection from '../components/discounts/ShippingSection.vue'
import ConditionsSections from '../components/discounts/ConditionsSections.vue'
import LimitsSections from '../components/discounts/LimitsSections.vue'
import ReportingSection from '../components/discounts/ReportingSection.vue'
import DiscountSummary from '../components/discounts/DiscountSummary.vue'
import DiscountTestCart from '../components/discounts/DiscountTestCart.vue'
import {
  blankDiscount,
  deleteDiscount,
  discountHeading,
  discountTypeBySlug,
  getDiscount,
  getEditorOptions,
  saveDiscount,
  statusKey,
} from '../data/discounts'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import { confirmLeave } from '../utils/confirmLeave'
import { createSequence } from '../utils/sequence'
import { useIsMobile } from '../utils/useIsMobile'

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()

const TABS = [
  { value: 'setup', label: __('Setup'), icon: 'lucide-sliders-horizontal' },
  { value: 'conditions', label: __('Conditions'), icon: 'lucide-list-checks' },
  { value: 'limits', label: __('Limits and dates'), icon: 'lucide-calendar-clock' },
  { value: 'reporting', label: __('Reporting'), icon: 'lucide-chart-column' },
]

const discount = ref(null)
const options = ref({ customer_groups: [], campaigns: [], discount_accounts: [], delivery_options: [] })
const loadError = ref(null)
// 'loading' | 'ready' | 'error' | 'saving' | 'toggling'. Save and Activate/Deactivate both write
// through save_discount, one shared request, so either one running shuts the other.
const status = ref('loading')
const busy = computed(() => status.value === 'saving' || status.value === 'toggling')
const triedSaving = ref(false)
const tab = ref('setup')

const isNew = computed(() => !discount.value?.name)
const heading = computed(() => (!discount.value || isNew.value ? __('New discount') : discountHeading(discount.value)))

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
  tab.value = 'setup'
  const editorOptions = await getEditorOptions()
  if (!loads.isLatest(ticket)) return
  options.value = editorOptions ?? options.value
  if (route.name === 'DiscountNew') {
    const type = discountTypeBySlug[route.params.type] ?? discountTypeBySlug.products
    discount.value = blankDiscount(type.value, options.value.currency)
  } else {
    const { data, error } = await getDiscount(route.params.id)
    if (!loads.isLatest(ticket)) return
    loadError.value = error
    discount.value = data
  }
  status.value = discount.value ? 'ready' : 'error'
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

const leaveUnsaved = () => confirmLeave(
    __('Discard unsaved changes?'),
    __('The changes to this discount have not been saved.'),
    __('Discard'),
  )

onBeforeRouteLeave(() => (isDirty.value ? leaveUnsaved() : true))
// Another discount opens in this same component, so the leave guard alone never sees it.
onBeforeRouteUpdate((to) => {
  if (!isDirty.value || (to.params.id && to.params.id === discount.value?.name)) return true
  return leaveUnsaved()
})
useEventListener(window, 'beforeunload', (event) => {
  if (isDirty.value) event.preventDefault()
})

async function save() {
  if (status.value !== 'ready') return
  const ticket = loads.current()
  status.value = 'saving'
  triedSaving.value = true
  try {
    const wasNew = isNew.value
    const saved = await saveDiscount(discount.value)
    if (!saved || !loads.isLatest(ticket)) return
    discount.value = saved
    await markSaved()
    toast.success(wasNew ? __('Discount created') : __('Saved'))
    if (wasNew) router.replace({ name: 'DiscountDetail', params: { id: saved.name } })
  } finally {
    if (loads.isLatest(ticket)) status.value = 'ready'
  }
}

function discard() {
  discount.value = JSON.parse(savedSnapshot.value)
  triedSaving.value = false
}

// Saves `enabled` alone, so it never publishes edits still waiting for Save.
async function toggleEnabled(enabled) {
  if (status.value !== 'ready') return
  const ticket = loads.current()
  status.value = 'toggling'
  try {
    const saved = await saveDiscount({ name: discount.value.name, enabled: enabled ? 1 : 0 })
    if (!saved || !loads.isLatest(ticket)) return
    const changes = { enabled: saved.enabled, status: saved.status }
    Object.assign(discount.value, changes)
    savedSnapshot.value = JSON.stringify({ ...JSON.parse(savedSnapshot.value), ...changes })
    toast.success(saved.enabled ? __('Discount switched on') : __('Discount switched off'))
  } finally {
    if (loads.isLatest(ticket)) status.value = 'ready'
  }
}

function remove() {
  dialog.danger({
    title: __('Delete {0}?', [heading.value]),
    message: __("Shoppers can no longer use it. Discounts already used on orders can't be deleted; switch it off instead."),
    confirmLabel: __('Delete discount'),
    onConfirm: async () => {
      if (!(await deleteDiscount(discount.value.name))) return
      // Deleted: edits made before it are gone with it, so leaving must not ask about them.
      savedSnapshot.value = JSON.stringify(discount.value)
      toast.success(__('Discount deleted'))
      router.replace('/discounts')
    },
  })
}

const breadcrumbs = computed(() => [
  ...(isMobile.value ? [] : [{ label: __('Discounts'), route: '/discounts' }]),
  { label: heading.value },
])

const hasValue = computed(() => ['Amount Off Products', 'Amount Off Order'].includes(discount.value?.discount_type))
</script>

<template>
  <AppPageHeader :title="heading" back-to="/discounts">
    <template #title>
      <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
      <StatusBadge v-if="discount?.status && !isNew" class="ms-1 shrink-0" :status="statusKey(discount.status)" />
    </template>
    <template v-if="discount && status !== 'loading'" #actions>
      <Dropdown
        v-if="!isNew"
        :options="[{ label: __('Delete discount'), icon: 'lucide-trash-2', theme: 'red', onClick: remove }]"
        align="end"
      >
        <Button icon="lucide-ellipsis" :label="__('More actions')" />
      </Dropdown>
      <template v-if="isNew || isDirty">
        <Button v-if="isDirty" :label="__('Discard')" variant="subtle" theme="gray" :disabled="busy" @click="discard" />
        <Button
          :label="__('Save')"
          variant="solid"
          theme="gray"
          :loading="status === 'saving'"
          :disabled="status === 'toggling'"
          @click="save"
        />
      </template>
      <Button
        v-else
        :label="discount.enabled ? __('Deactivate') : __('Activate')"
        variant="subtle"
        theme="gray"
        :loading="status === 'toggling'"
        :disabled="status === 'saving'"
        @click="toggleEnabled(!discount.enabled)"
      />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <EmptyState
      v-if="loadError"
      icon="lucide-triangle-alert"
      :title="__('Could not load this discount')"
      :description="errorMessage(loadError)"
    />
    <LoadingText v-else-if="!discount" />

    <div v-else class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <Tabs v-model="tab" class="order-2 min-w-0 lg:order-1">
        <TabList variant="underline">
          <TabTrigger v-for="item in TABS" :key="item.value" :value="item.value" :label="item.label" :icon-left="isMobile ? undefined : item.icon" />
        </TabList>

        <TabPanel value="setup">
          <div class="space-y-5 pt-5">
            <CodeSection v-model:discount="discount" />
            <ValueSection v-if="hasValue" v-model:discount="discount" :currencies="options.currencies" :company-currency="options.currency" />
            <AppliesToSection v-if="discount.discount_type === 'Amount Off Products'" v-model:discount="discount" />
            <BuyXGetYSection v-if="discount.discount_type === 'Buy X Get Y'" v-model:discount="discount" />
            <ShippingSection
              v-if="discount.discount_type === 'Free Shipping'"
              v-model:discount="discount"
              :delivery-options="options.delivery_options"
            />
          </div>
        </TabPanel>

        <TabPanel value="conditions">
          <div class="space-y-5 pt-5">
            <ConditionsSections
              v-model:discount="discount"
              :customer-group-options="options.customer_groups"
              :show-errors="triedSaving"
            />
          </div>
        </TabPanel>

        <TabPanel value="limits">
          <div class="space-y-5 pt-5">
            <LimitsSections v-model:discount="discount" />
          </div>
        </TabPanel>

        <TabPanel value="reporting">
          <div class="space-y-5 pt-5">
            <ReportingSection
              v-model:discount="discount"
              :campaigns="options.campaigns"
              :discount-accounts="options.discount_accounts"
            />
          </div>
        </TabPanel>
      </Tabs>

      <aside class="order-1 space-y-5 lg:sticky lg:top-5 lg:order-2">
        <DiscountSummary :discount="discount" />
        <DiscountTestCart v-if="discount.discount_type !== 'Free Shipping'" :discount="discount" />
      </aside>
    </div>
  </PageBody>
</template>
