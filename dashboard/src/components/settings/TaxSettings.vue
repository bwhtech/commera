<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Alert, Button, FormControl, Select, SettingsBody, SettingsRow, TextInput, toast } from 'frappe-ui'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import SettingsSkeleton from './SettingsSkeleton.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../../data/api'
import { exactMoney as money } from '../../data/format'
import { __ } from '../../data/translation'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'

const props = defineProps({
  // Opening the Taxes tab should fetch; switching away and back should not.
  active: { type: Boolean, default: false },
})

const settings = useAdminRead('taxes.get_tax_settings', { immediate: false, onSuccess: adoptSettings })
const saveAction = useAdminAction('taxes.save_tax_settings')
const createAction = useAdminAction('taxes.create_store_tax_rate')
const addressAction = useAdminAction('taxes.save_company_gst_address')
const { values, adopt, commit } = useSettingsAutosave(saveAction)

const data = ref(null)
const india = computed(() => data.value?.india)
// The price basis changes what every shopper pays, so it waits for a confirmation.
const pendingBasis = ref(null)
const addingAddress = ref(false)
const addressForm = reactive({ address_line1: '', city: '', state: '', pincode: '' })

function flatten(record) {
  return {
    default_tax_template: record.default_tax_template ?? '',
    prices_include_tax: record.prices_include_tax ?? '',
    invoice_format: record.invoice_format ?? '',
    gst_status: record.india?.gst_status ?? '',
    gstin: record.india?.gstin ?? '',
    company_address: record.india?.company_address ?? '',
  }
}

function adoptSettings(record) {
  pendingBasis.value = null
  data.value = record
  adopt(flatten(record))
}

watch(
  () => props.active,
  (active) => {
    if (active && !data.value && !settings.loading) settings.reload()
  },
  { immediate: true },
)

function save(fieldname, value, label) {
  return commit(fieldname, value, label, adoptSettings)
}

const isRegional = computed(() => data.value?.status === 'regional')

const rateSetup = computed(() => data.value?.rate_setup)
const creatingRate = ref(false)
const rateForm = reactive({ title: '', rate: '', account: '', parent_account: '' })
const postingToGroup = computed(() => Boolean(rateSetup.value?.parent_accounts.length))
const accountOptions = computed(() => {
  const setup = rateSetup.value
  if (!setup) return []
  return (postingToGroup.value ? setup.parent_accounts : setup.accounts).map((value) => ({ label: value, value }))
})

function openRateForm() {
  pendingBasis.value = null
  const only = accountOptions.value.length === 1 ? accountOptions.value[0].value : ''
  Object.assign(rateForm, {
    title: '',
    rate: '',
    account: postingToGroup.value ? '' : only,
    parent_account: postingToGroup.value ? only : '',
  })
  creatingRate.value = true
}

async function createRate() {
  const saved = await trySubmit(createAction, { ...rateForm, rate: Number(rateForm.rate) })
  if (!saved) return
  adoptSettings(createAction.data)
  creatingRate.value = false
}

const statusText = computed(() => {
  const status = data.value?.status
  if (status === 'regional') return __('The place of supply determines GST. A separate store rate does not apply.')
  if (status === 'store_rate') return __('Your store rate applies to orders in your main market.')
  if (status === 'erp_rules') {
    return __(
      'Tax Rules or market tax templates set up in ERP decide the tax. Products charge no tax unless one applies.',
    )
  }
  return __('Choose a rate to start charging tax in your main market.')
})

const rateOptions = computed(() => [
  { label: __('No store rate'), value: '' },
  ...(data.value?.tax_rate_options ?? []).map((row) => ({ label: row.label, value: row.value })),
])

const basisOptions = computed(() => {
  const options = [
    {
      label: !data.value?.can_set_price_basis
        ? __('Use template defaults')
        : data.value?.templates_include_tax
          ? __('Template default (tax included)')
          : __('Template default (tax added)'),
      value: '',
    },
    { label: __('Prices include tax'), value: 'Yes' },
    { label: __('Tax is added at checkout'), value: 'No' },
  ]
  if (data.value?.can_set_price_basis) return options
  return options.filter(({ value }) => !value || value === values.value.prices_include_tax)
})

const invoiceOptions = computed(() => data.value?.invoice_format_options ?? [])

function includesTax(basis) {
  return basis === 'Yes' || (basis === '' && Boolean(data.value?.templates_include_tax))
}

const basisPreview = computed(() => {
  if (!data.value?.can_set_price_basis) return __('Each tax template will determine how prices include tax.')
  const preview = data.value?.price_basis_preview
  if (!preview || pendingBasis.value === null) return ''
  const rate = `${preview.rate}%`
  if (includesTax(pendingBasis.value)) {
    const row = preview.included
    return __('A product priced {0} costs the shopper {0}, of which {1} is tax at {2}.', [
      money(row.total),
      money(row.tax),
      rate,
    ])
  }
  const row = preview.added
  return __('A product priced {0} costs the shopper {1}: {2} tax at {3} is added.', [
    money(row.net),
    money(row.total),
    money(row.tax),
    rate,
  ])
})

function askBasis(value) {
  pendingBasis.value = value === values.value.prices_include_tax ? null : value
}

async function confirmBasis() {
  const value = pendingBasis.value
  pendingBasis.value = null
  await save('prices_include_tax', value, __('Price basis'))
}

const gstStatusOptions = computed(() => [
  { label: __('Registered for GST'), value: 'registered' },
  { label: __('Composition scheme'), value: 'composition' },
  { label: __('Not registered'), value: 'unregistered' },
])

const addressOptions = computed(() =>
  (india.value?.addresses ?? []).map((row) => ({
    label: row.state ? `${row.title} · ${row.state}` : row.title,
    value: row.name,
  })),
)

const stateOptions = computed(() => (india.value?.states ?? []).map((state) => ({ label: state, value: state })))

const missingText = computed(() => {
  const labels = {
    gstin: __('your GSTIN'),
    address: __('a business address with your GSTIN'),
    gst_accounts: __('GST accounts in GST Settings'),
  }
  const missing = (india.value?.missing ?? []).map((key) => labels[key]).filter(Boolean)
  return missing.length ? __('GST needs {0} before it can be charged.', [missing.join(', ')]) : ''
})

const erpRows = computed(() => [
  {
    label: __('Sales tax templates'),
    value: String(data.value?.tax_rate_options?.length ?? 0),
    url: data.value?.erp_links?.tax_templates,
  },
  {
    label: __('Tax by address'),
    value: data.value?.tax_basis === 'Shipping Address' ? __('Delivery address') : __('Billing address'),
    url: data.value?.erp_links?.accounts_settings,
  },
  {
    label: __('Tax Rules'),
    value: String(data.value?.tax_rule_count ?? 0),
    url: data.value?.erp_links?.tax_rules,
  },
])

const gstRows = computed(() => {
  const gst = india.value?.erp_settings
  if (!gst) return []
  const onOff = (flag) => (flag ? __('On') : __('Off'))
  return [
    { label: __('HSN / SAC digits'), value: gst.min_hsn_digits },
    { label: __('HSN code required'), value: onOff(gst.validate_hsn_code) },
    { label: __('GSTIN check after orders'), value: onOff(gst.gstin_lookup) },
    { label: __('e-Invoice'), value: onOff(gst.e_invoice) },
    { label: __('e-Waybill'), value: onOff(gst.e_waybill) },
  ]
})

async function onGstStatusChange(status) {
  if (india.value?.gst_status === 'unregistered') {
    values.value.gst_status = status
    return
  }
  await save('gst_status', status, __('GST status'))
}

async function onGstinChange(rawValue) {
  const gstin = rawValue.trim().toUpperCase()
  if (india.value?.gst_status === 'unregistered' && values.value.gst_status !== 'unregistered') {
    if (!gstin) return
    const saved = await trySubmit(saveAction, { gst_status: values.value.gst_status, gstin })
    if (!saved) return
    adoptSettings(saveAction.data)
    toast.success(__('{0} saved', [__('GST registration')]))
    return
  }
  await save('gstin', gstin, __('GSTIN'))
}

function openAddressForm() {
  Object.assign(addressForm, { address_line1: '', city: '', state: india.value?.company_state ?? '', pincode: '' })
  addingAddress.value = true
}

async function saveAddress() {
  const saved = await trySubmit(addressAction, { ...addressForm, gstin: values.value.gstin || undefined })
  if (!saved) return
  adoptSettings(addressAction.data)
  addingAddress.value = false
}
</script>

<template>
  <SettingsPanelHeader
    :title="__('Taxes')"
    :description="__('Manage store rates, product prices and invoice layout.')"
  />

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="settings.error && !data"
      compact
      icon="lucide-triangle-alert"
      :title="__('This could not be loaded')"
      :description="__('Your tax settings are unchanged.')"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" @click="settings.reload()" />
    </EmptyState>

    <SettingsSkeleton v-else-if="!data" :rows="5" />

    <div v-else class="divide-y divide-outline-gray-1">
      <SettingsRow :title="__('Store tax rate')" :description="statusText">
        <span v-if="isRegional" class="text-base text-ink-gray-7">{{ __('Automatic · India GST') }}</span>
        <div v-else class="flex w-full flex-col items-start gap-1 sm:w-72">
          <Select
            v-if="data.tax_rate_options.length"
            class="w-full"
            :model-value="values.default_tax_template"
            :options="rateOptions"
            :disabled="saveAction.loading || creatingRate"
            @update:model-value="save('default_tax_template', $event ?? '', __('Store tax rate'))"
          />
          <Button
            v-if="rateSetup && !creatingRate"
            :variant="data.tax_rate_options.length ? 'ghost' : 'solid'"
            :size="data.tax_rate_options.length ? 'sm' : 'md'"
            icon-left="lucide-plus"
            :disabled="saveAction.loading"
            :label="__('Create tax rate')"
            @click="openRateForm"
          />
          <span v-if="!rateSetup && !data.tax_rate_options.length" class="text-p-sm text-ink-gray-7">
            {{ __('Ask your ERP administrator to set up a sales tax template for this company.') }}
          </span>
        </div>
      </SettingsRow>

      <form v-if="creatingRate && rateSetup && !isRegional" class="space-y-3 py-4" @submit.prevent="createRate">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('New store tax rate') }}</h3>
        <div class="grid gap-3 sm:grid-cols-2">
          <FormControl
            v-model="rateForm.title"
            :label="__('Tax name')"
            :placeholder="__('Sales tax')"
            maxlength="80"
            required
          />
          <FormControl
            v-model="rateForm.rate"
            type="number"
            :label="__('Rate (%)')"
            min="0.001"
            max="100"
            step="0.001"
            required
          />
        </div>
        <template v-if="postingToGroup">
          <FormControl
            v-model="rateForm.parent_account"
            type="select"
            :label="__('Parent account')"
            :options="accountOptions"
            required
          />
          <p class="text-p-sm text-ink-gray-6">
            {{
              __('ERPNext will create the account “{0}” under this group and a sales tax template for {1}.', [
                rateSetup.new_account_name,
                data.company,
              ])
            }}
          </p>
        </template>
        <template v-else>
          <FormControl
            v-model="rateForm.account"
            type="select"
            :label="__('Sales tax account')"
            :options="accountOptions"
            :placeholder="__('Select an account')"
            required
          />
          <p class="text-p-sm text-ink-gray-6">
            {{ __('ERPNext will create a sales tax template for {0}.', [data.company]) }}
          </p>
        </template>
        <div class="flex gap-2">
          <Button
            type="submit"
            variant="solid"
            :label="__('Create and apply')"
            :loading="createAction.loading"
            :disabled="!rateForm.title.trim() || !rateForm.rate || !(rateForm.account || rateForm.parent_account)"
          />
          <Button type="button" :label="__('Cancel')" :disabled="createAction.loading" @click="creatingRate = false" />
        </div>
      </form>

      <div v-if="(data.status !== 'off' || values.prices_include_tax) && !creatingRate" class="py-3">
        <SettingsRow
          class="!py-0"
          :title="__('Product prices')"
          :description="
            data.can_set_price_basis
              ? __('Applies to this store only.')
              : __('Set a tax rate without fixed amounts to choose this.')
          "
        >
          <Select
            class="w-full sm:w-72"
            :model-value="pendingBasis ?? values.prices_include_tax"
            :options="basisOptions"
            :disabled="(!data.can_set_price_basis && !values.prices_include_tax) || saveAction.loading"
            @update:model-value="askBasis($event ?? '')"
          />
        </SettingsRow>
        <Alert v-if="pendingBasis !== null" class="mt-3" theme="yellow" :title="__('Shoppers will pay differently')">
          <p class="text-p-sm text-ink-gray-7">{{ basisPreview }}</p>
          <div class="mt-2 flex gap-2">
            <Button size="sm" variant="solid" :label="__('Change prices')" @click="confirmBasis" />
            <Button size="sm" variant="subtle" theme="gray" :label="__('Cancel')" @click="pendingBasis = null" />
          </div>
        </Alert>
      </div>

      <SettingsRow :title="__('Invoice layout')" :description="__('The PDF a customer gets for an order.')">
        <Select
          class="w-full sm:w-72"
          :model-value="values.invoice_format"
          :options="invoiceOptions"
          :disabled="saveAction.loading"
          @update:model-value="save('invoice_format', $event, __('Invoice layout'))"
        />
      </SettingsRow>

      <template v-if="india">
        <div class="py-3">
          <h3 class="text-base font-medium text-ink-gray-8">{{ __('India GST') }}</h3>
          <p class="mt-1 text-p-sm text-ink-gray-6">
            {{
              india.can_edit
                ? __('These are your company’s GST details in ERP. Changing them here changes them there.')
                : __('Your company’s GST details in ERP. You need ERP access to the company to change them.')
            }}
          </p>
          <p v-if="missingText" class="mt-2 text-p-sm text-ink-amber-7">{{ missingText }}</p>
        </div>

        <SettingsRow
          v-if="data.gst_templates.length"
          :title="__('GST templates')"
          :description="__('India Compliance selects the template for each order.')"
        >
          <div class="space-y-1 text-base text-ink-gray-7">
            <div v-for="name in data.gst_templates" :key="name">{{ name }}</div>
          </div>
        </SettingsRow>

        <SettingsRow :title="__('GST status')">
          <Select
            class="w-full sm:w-72"
            :model-value="values.gst_status"
            :options="gstStatusOptions"
            :disabled="!india.can_edit || saveAction.loading"
            @update:model-value="onGstStatusChange($event)"
          />
        </SettingsRow>

        <template v-if="values.gst_status !== 'unregistered'">
          <SettingsRow :title="__('GSTIN')" :description="__('Checked offline when saved.')">
            <TextInput
              class="w-full sm:w-72 uppercase tabular-nums"
              :model-value="values.gstin"
              maxlength="15"
              :disabled="!india.can_edit || saveAction.loading"
              @change="onGstinChange($event.target.value)"
            />
          </SettingsRow>

          <SettingsRow :title="__('Business address')" :description="__('Your GST state comes from this address.')">
            <div class="flex w-full flex-col gap-2 sm:w-72">
              <Select
                :model-value="values.company_address"
                :options="addressOptions"
                :placeholder="__('Choose an address')"
                :disabled="!india.can_edit || saveAction.loading"
                @update:model-value="save('company_address', $event, __('Business address'))"
              />
              <Button
                v-if="india.can_add_address && !addingAddress"
                size="sm"
                variant="ghost"
                :label="__('Add address')"
                @click="openAddressForm"
              />
            </div>
          </SettingsRow>

          <div v-if="addingAddress" class="grid gap-3 py-3 sm:grid-cols-2">
            <TextInput v-model="addressForm.address_line1" class="sm:col-span-2" :placeholder="__('Address')" />
            <TextInput v-model="addressForm.city" :placeholder="__('City')" />
            <Select v-model="addressForm.state" :options="stateOptions" :placeholder="__('State')" />
            <TextInput v-model="addressForm.pincode" inputmode="numeric" maxlength="6" :placeholder="__('PIN code')" />
            <div class="flex gap-2 sm:col-span-2">
              <Button
                variant="solid"
                :label="__('Save address')"
                :loading="addressAction.loading"
                @click="saveAddress"
              />
              <Button variant="subtle" theme="gray" :label="__('Cancel')" @click="addingAddress = false" />
            </div>
          </div>
        </template>
        <details class="py-3 text-base text-ink-gray-8">
          <summary class="cursor-pointer font-medium">{{ __('GST settings in ERPNext') }}</summary>
          <dl class="mt-3 divide-y divide-outline-gray-1">
            <div v-for="row in gstRows" :key="row.label" class="flex items-center justify-between gap-3 py-2 text-base">
              <dt class="min-w-0 text-ink-gray-7">{{ row.label }}</dt>
              <dd class="flex shrink-0 items-center gap-3">
                <span class="tabular-nums text-ink-gray-8">{{ row.value }}</span>
              </dd>
            </div>
          </dl>
          <a
            v-if="india.erp_settings.url"
            :href="india.erp_settings.url"
            target="_blank"
            rel="noopener"
            class="inline-flex items-center gap-1 text-sm font-medium text-ink-gray-7 hover:text-ink-gray-9"
          >
            {{ __('Open in ERP') }}
            <span class="lucide-arrow-up-right size-3.5 rtl:-scale-x-100" aria-hidden="true" />
          </a>
        </details>
      </template>

      <div class="py-3">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('ERPNext tax settings') }}</h3>
        <p class="mt-1 text-p-sm text-ink-gray-6">
          {{ __('These apply to all of ERP, so they are changed there.') }}
        </p>
        <dl class="mt-3 divide-y divide-outline-gray-1">
          <div v-for="row in erpRows" :key="row.label" class="flex items-center justify-between gap-3 py-2 text-base">
            <dt class="min-w-0 text-ink-gray-7">{{ row.label }}</dt>
            <dd class="flex shrink-0 items-center gap-3">
              <span class="tabular-nums text-ink-gray-8">{{ row.value }}</span>
              <a
                v-if="row.url"
                :href="row.url"
                target="_blank"
                rel="noopener"
                class="inline-flex items-center gap-1 text-sm font-medium text-ink-gray-7 hover:text-ink-gray-9"
              >
                {{ __('Open in ERP') }}
                <span class="lucide-arrow-up-right size-3.5 rtl:-scale-x-100" aria-hidden="true" />
              </a>
            </dd>
          </div>
        </dl>
      </div>
    </div>
  </SettingsBody>
</template>
