<script setup>
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { Alert, Badge, Button, FormControl, Select, SettingsRow, TextInput, toast } from 'frappe-ui'
import { trySubmit, useAdminAction } from '../../data/api'
import { __ } from '../../data/translation'

const props = defineProps({
  india: { type: Object, required: true },
  values: { type: Object, required: true },
  gstTemplates: { type: Array, default: () => [] },
  companyAbbr: { type: String, default: '' },
  isSaving: { type: Function, required: true },
  save: { type: Function, required: true },
  saveAction: { type: Object, required: true },
  adoptSettings: { type: Function, required: true },
  openExternal: { type: Function, required: true },
})

const emit = defineEmits(['saving-field', 'update:gst-status'])

const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/

const addressAction = useAdminAction('taxes.save_company_gst_address')
const gstinDraft = ref(props.values.gstin ?? '')
const gstinError = ref('')
const addingAddress = ref(false)
const complianceOpen = ref(false)
const addressFormRef = ref(null)
const addButtonRef = ref(null)
const addressForm = reactive({ address_line1: '', city: '', state: '', pincode: '' })

watch(
  () => props.values.gstin,
  (next) => {
    gstinDraft.value = next ?? ''
  },
)

const gstStatusOptions = computed(() => [
  { label: __('Registered for GST'), value: 'registered' },
  { label: __('Composition scheme'), value: 'composition' },
  { label: __('Not registered'), value: 'unregistered' },
])

const gstStatusLabel = computed(
  () => gstStatusOptions.value.find((row) => row.value === props.values.gst_status)?.label || props.values.gst_status,
)

const addressOptions = computed(() =>
  (props.india.addresses ?? []).map((row) => ({
    label: row.state ? `${row.title} · ${row.state}` : row.title,
    value: row.name,
  })),
)

const selectedAddressLabel = computed(
  () => addressOptions.value.find((row) => row.value === props.values.company_address)?.label || __('Not set'),
)

const stateOptions = computed(() => (props.india.states ?? []).map((state) => ({ label: state, value: state })))

const gstTemplateLabels = computed(() => {
  const suffix = props.companyAbbr ? ` - ${props.companyAbbr}` : ''
  return props.gstTemplates.map((name) => (suffix && name.endsWith(suffix) ? name.slice(0, -suffix.length) : name))
})

const missingText = computed(() => {
  const labels = {
    gstin: __('your GSTIN'),
    address: __('a business address with your GSTIN'),
    gst_accounts: __('GST accounts in GST Settings'),
  }
  const missing = (props.india.missing ?? []).map((key) => labels[key]).filter(Boolean)
  return missing.length ? __('GST needs {0} before it can be charged.', [missing.join(', ')]) : ''
})

const gstRows = computed(() => {
  const gst = props.india.erp_settings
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

const gstComplianceSummary = computed(() => {
  const gst = props.india.erp_settings
  if (!gst) return ''
  return __('HSN {0} digits · e-Invoice {1} · e-Waybill {2}', [
    gst.min_hsn_digits,
    gst.e_invoice ? __('on') : __('off'),
    gst.e_waybill ? __('on') : __('off'),
  ])
})

const canSaveAddress = computed(
  () =>
    Boolean(addressForm.address_line1.trim()) &&
    Boolean(addressForm.city.trim()) &&
    Boolean(addressForm.state) &&
    /^\d{6}$/.test(addressForm.pincode.trim()),
)

async function onGstStatusChange(status) {
  gstinError.value = ''
  if (props.india.gst_status === 'unregistered') {
    emit('update:gst-status', status)
    return
  }
  await props.save('gst_status', status, __('GST status'))
}

async function onGstinChange(rawValue) {
  const gstin = rawValue.trim().toUpperCase()
  gstinDraft.value = gstin
  if (gstin && !GSTIN_PATTERN.test(gstin)) {
    gstinError.value = __('Enter a valid 15-character GSTIN.')
    return
  }
  gstinError.value = ''
  if (props.india.gst_status === 'unregistered' && props.values.gst_status !== 'unregistered') {
    if (!gstin) return
    emit('saving-field', 'gstin')
    try {
      const saved = await trySubmit(props.saveAction, { gst_status: props.values.gst_status, gstin })
      if (!saved) return
      props.adoptSettings(props.saveAction.data)
      toast.success(__('{0} saved', [__('GST registration')]))
    } finally {
      emit('saving-field', '')
    }
    return
  }
  await props.save('gstin', gstin, __('GSTIN'))
}

async function openAddressForm() {
  Object.assign(addressForm, { address_line1: '', city: '', state: props.india.company_state ?? '', pincode: '' })
  addingAddress.value = true
  await nextTick()
  const form = addressFormRef.value
  form?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  form?.querySelector?.('input')?.focus?.()
}

async function closeAddressForm() {
  addingAddress.value = false
  await nextTick()
  addButtonRef.value?.$el?.focus?.()
}

async function saveAddress() {
  if (!canSaveAddress.value) return
  const saved = await trySubmit(addressAction, { ...addressForm, gstin: props.values.gstin || undefined })
  if (!saved) return
  props.adoptSettings(addressAction.data)
  await closeAddressForm()
}
</script>

<template>
  <section class="border-t border-outline-gray-1 pt-5">
    <h3 class="text-lg-semibold text-ink-gray-9">{{ __('India GST') }}</h3>
    <p class="mt-1 text-base leading-5 text-ink-gray-6">
      {{
        india.can_edit
          ? __('Used on your GST invoices.')
          : __('Used on your GST invoices. You need company write access to change these.')
      }}
    </p>
    <Alert v-if="missingText" class="mt-3" theme="amber" :title="missingText" />

    <div class="mt-1 divide-y divide-outline-gray-1">
      <SettingsRow :title="__('GST status')" :description="__('Sets how GST is charged.')">
        <Select
          v-if="india.can_edit"
          class="w-full sm:w-72 max-sm:h-10"
          :model-value="values.gst_status"
          :options="gstStatusOptions"
          :disabled="isSaving('gst_status')"
          @update:model-value="onGstStatusChange($event)"
        />
        <span v-else class="w-full text-base text-ink-gray-7 sm:w-72">{{ gstStatusLabel }}</span>
      </SettingsRow>

      <template v-if="values.gst_status !== 'unregistered'">
        <SettingsRow :title="__('GSTIN')" :description="__('Format checked when saved.')">
          <div v-if="india.can_edit" class="w-full sm:w-72">
            <TextInput
              v-model="gstinDraft"
              class="w-full [&_input]:uppercase [&_input]:tabular-nums max-sm:[&_input]:h-10"
              maxlength="15"
              :error="gstinError"
              :disabled="isSaving('gstin')"
              @input="gstinError = ''"
              @change="onGstinChange($event.target.value)"
            />
          </div>
          <span v-else class="w-full text-base tabular-nums text-ink-gray-7 sm:w-72">
            {{ values.gstin || __('Not set') }}
          </span>
        </SettingsRow>

        <div>
          <SettingsRow :title="__('Business address')" :description="__('Sets your GST state.')">
            <div v-if="india.can_edit" class="flex w-full items-center gap-2 sm:w-72">
              <Select
                v-if="addressOptions.length"
                class="min-w-0 flex-1 max-sm:h-10"
                :model-value="values.company_address"
                :options="addressOptions"
                :placeholder="__('Choose an address')"
                :disabled="isSaving('company_address')"
                @update:model-value="save('company_address', $event, __('Business address'))"
              />
              <Button
                v-if="india.can_add_address && addressOptions.length"
                ref="addButtonRef"
                class="shrink-0 max-sm:h-10"
                variant="subtle"
                theme="gray"
                icon-left="lucide-plus"
                :label="__('Add')"
                :disabled="addingAddress"
                @click="openAddressForm"
              />
              <Button
                v-else-if="india.can_add_address"
                ref="addButtonRef"
                class="max-sm:h-10"
                variant="subtle"
                theme="gray"
                icon-left="lucide-plus"
                :label="__('Add address')"
                :disabled="addingAddress"
                @click="openAddressForm"
              />
              <span v-else-if="!addressOptions.length" class="text-p-sm text-ink-gray-6">
                {{ __('No business address yet.') }}
              </span>
            </div>
            <span v-else class="w-full text-base text-ink-gray-7 sm:w-72">{{ selectedAddressLabel }}</span>
          </SettingsRow>

          <Transition
            enter-active-class="transition duration-150 ease-out motion-reduce:transition-none"
            enter-from-class="opacity-0 -translate-y-1"
            leave-active-class="transition duration-100 ease-out motion-reduce:transition-none"
            leave-to-class="opacity-0 -translate-y-1"
          >
            <div v-if="addingAddress" class="pb-3.5">
              <form
                ref="addressFormRef"
                class="rounded-5 border border-outline-gray-2 bg-surface-gray-1/50 p-4"
                @submit.prevent="saveAddress"
              >
                <h4 class="text-base-medium text-ink-gray-9">{{ __('New business address') }}</h4>
                <div class="mt-3 grid gap-3 sm:grid-cols-2">
                  <FormControl
                    v-model="addressForm.address_line1"
                    class="sm:col-span-2"
                    :label="__('Address')"
                    :placeholder="__('Street address')"
                    required
                  />
                  <FormControl v-model="addressForm.city" :label="__('City')" :placeholder="__('City')" required />
                  <Select
                    v-model="addressForm.state"
                    class="max-sm:[&_button]:h-10"
                    :label="__('State')"
                    :options="stateOptions"
                    :placeholder="__('Choose state')"
                    required
                  />
                  <FormControl
                    v-model="addressForm.pincode"
                    :label="__('PIN code')"
                    inputmode="numeric"
                    maxlength="6"
                    :placeholder="__('6-digit PIN')"
                    required
                  />
                </div>
                <div class="mt-4 flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    theme="gray"
                    :label="__('Cancel')"
                    :disabled="addressAction.loading"
                    @click="closeAddressForm"
                  />
                  <Button
                    type="submit"
                    variant="outline"
                    theme="gray"
                    :label="__('Save address')"
                    :loading="addressAction.loading"
                    :disabled="!canSaveAddress"
                  />
                </div>
              </form>
            </div>
          </Transition>
        </div>
      </template>

      <div>
        <button
          type="button"
          class="group flex w-full items-center justify-between gap-3 py-3.5 text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
          aria-controls="gst-compliance-panel"
          :aria-expanded="complianceOpen"
          @click="complianceOpen = !complianceOpen"
        >
          <div class="min-w-0 flex-1">
            <div
              class="text-base-medium leading-tighter text-ink-gray-8 transition-colors duration-150 group-hover:text-ink-gray-9"
            >
              {{ __('GST compliance') }}
            </div>
            <p v-if="gstComplianceSummary" class="mt-1 text-base leading-5 text-ink-gray-6">
              {{ gstComplianceSummary }}
            </p>
          </div>
          <span
            :class="[
              'lucide-chevron-down size-4 shrink-0 text-ink-gray-5 transition-transform duration-200 ease-out motion-reduce:transition-none',
              complianceOpen && 'rotate-180',
            ]"
            aria-hidden="true"
          />
        </button>

        <div
          id="gst-compliance-panel"
          class="grid grid-cols-[minmax(0,1fr)] transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
          :class="complianceOpen ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'"
        >
          <div class="min-w-0 overflow-hidden" :inert="!complianceOpen || undefined">
            <div class="mb-3.5 rounded-5 border border-outline-gray-2 bg-surface-gray-1/40 px-4 py-1">
              <dl class="divide-y divide-outline-gray-1">
                <div
                  v-if="gstTemplateLabels.length"
                  class="flex flex-col gap-2 py-2.5 sm:flex-row sm:items-center sm:justify-between"
                >
                  <dt class="shrink-0 text-sm text-ink-gray-6">{{ __('GST templates') }}</dt>
                  <dd class="flex flex-wrap gap-1.5 sm:justify-end">
                    <Badge
                      v-for="label in gstTemplateLabels"
                      :key="label"
                      variant="subtle"
                      theme="gray"
                      size="md"
                      :label="label"
                    />
                  </dd>
                </div>
                <div
                  v-for="row in gstRows"
                  :key="row.label"
                  class="flex items-center justify-between gap-3 py-2 text-sm"
                >
                  <dt class="min-w-0 text-ink-gray-6">{{ row.label }}</dt>
                  <dd class="shrink-0 font-medium tabular-nums text-ink-gray-8">{{ row.value }}</dd>
                </div>
              </dl>
              <div v-if="india.erp_settings.url" class="border-t border-outline-gray-1 py-2">
                <Button
                  class="-ms-2"
                  variant="ghost"
                  theme="gray"
                  size="sm"
                  icon-right="lucide-arrow-up-right"
                  :label="__('Manage GST settings')"
                  @click="openExternal(india.erp_settings.url)"
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
