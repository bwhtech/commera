<script setup>
import { computed, nextTick, reactive, ref, watch } from 'vue'
import { Alert, Badge, Button, Select, SettingsRow, TextInput, toast } from 'frappe-ui'
import GstAddressFields from '../GstAddressFields.vue'
import { trySubmit, useAdminAction } from '../../data/api'
import { language } from '../../data/boot'
import { __ } from '../../data/translation'
import { useGstinLookup } from '../../data/useGstinLookup'
import { emptyGstAddress, hasAddressForGstin, isGstAddressComplete, isGstin, normalizeGstin } from '../../ia/gstAddress'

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

const addressAction = useAdminAction('taxes.save_company_gst_address')
const gstinDraft = ref(props.values.gstin ?? '')
const gstinError = ref('')
const addingAddress = ref(false)
const complianceOpen = ref(false)
const addressFormRef = ref(null)
const addButtonRef = ref(null)
const addressForm = reactive(emptyGstAddress())

const isRegistering = computed(() => {
  const gstin = normalizeGstin(gstinDraft.value)
  return (
    Boolean(props.india.can_add_address) &&
    gstin !== props.values.gstin &&
    isGstin(gstin) &&
    !hasAddressForGstin(props.india.addresses ?? [], gstin, props.india.company_address)
  )
})
const showsAddressForm = computed(() => addingAddress.value || isRegistering.value)
const isAddressMissing = computed(() => (props.india.missing ?? []).includes('address'))
const lookupGstin = computed(() => {
  if (isRegistering.value) return gstinDraft.value
  return addingAddress.value && isAddressMissing.value ? props.values.gstin : ''
})
const { profile, isLookingUp } = useGstinLookup(() => lookupGstin.value, addressForm)
const profileText = computed(() => {
  if (isLookingUp.value) return __('Looking up…')
  return [profile.value?.business_name, profile.value?.status].filter(Boolean).join(' · ')
})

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

const gstTemplateLabels = computed(() => {
  const suffix = props.companyAbbr ? ` - ${props.companyAbbr}` : ''
  return props.gstTemplates.map((name) => (suffix && name.endsWith(suffix) ? name.slice(0, -suffix.length) : name))
})

const LIST = new Intl.ListFormat([language, 'en'], { type: 'conjunction' })

const missingText = computed(() => {
  const labels = {
    gstin: __('your GSTIN'),
    gst_accounts: __('GST accounts in GST Settings'),
  }
  const missing = (props.india.missing ?? []).map((key) => labels[key]).filter(Boolean)
  return missing.length ? __('GST needs {0} before it can be charged.', [LIST.format(missing)]) : ''
})

const gstinDescription = computed(() =>
  props.india.gst_status === 'unregistered' && props.values.gst_status !== 'unregistered'
    ? __('Enter your 15-character GSTIN to save this GST status.')
    : __('15-character GSTIN. Checked when saved.'),
)

const blockedText = computed(() =>
  [__('Add the business address for your GSTIN.'), missingText.value].filter(Boolean).join(' '),
)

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

const canSaveAddress = computed(() => isGstAddressComplete(addressForm))
const isSavingAddress = computed(() => addressAction.loading || (isRegistering.value && props.saveAction.loading))

async function onGstStatusChange(status) {
  gstinError.value = ''
  if (props.india.gst_status === 'unregistered') {
    emit('update:gst-status', status)
    return
  }
  await props.save('gst_status', status, __('GST status'))
}

async function onGstinChange(rawValue) {
  const gstin = normalizeGstin(rawValue)
  gstinDraft.value = gstin
  if (gstin && !isGstin(gstin)) {
    gstinError.value = __('Enter a valid 15-character GSTIN.')
    return
  }
  gstinError.value = ''
  if (isRegistering.value) return
  if (props.india.gst_status === 'unregistered' && props.values.gst_status !== 'unregistered') {
    if (gstin) await submitRegistration({ gstin })
    return
  }
  await props.save('gstin', gstin, __('GSTIN'))
}

async function submitRegistration(params) {
  emit('saving-field', 'gstin')
  try {
    const saved = await trySubmit(props.saveAction, { gst_status: props.values.gst_status, ...params })
    if (!saved) return
    props.adoptSettings(props.saveAction.data)
    toast.success(__('{0} saved', [__('GST registration')]))
  } finally {
    emit('saving-field', '')
  }
}

async function openAddressForm() {
  Object.assign(addressForm, emptyGstAddress(), { state: props.india.company_state ?? '' })
  addingAddress.value = true
  await nextTick()
  const form = addressFormRef.value
  form?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  form?.querySelector?.('input')?.focus?.()
}

async function closeAddressForm() {
  addingAddress.value = false
  if (isRegistering.value) gstinDraft.value = props.values.gstin ?? ''
  await nextTick()
  addButtonRef.value?.$el?.focus?.()
}

async function saveAddress() {
  if (!canSaveAddress.value) return
  if (isRegistering.value) {
    await submitRegistration({ gstin: normalizeGstin(gstinDraft.value), gst_address: { ...addressForm } })
    return
  }
  const saved = await trySubmit(addressAction, { ...addressForm, gstin: props.values.gstin || undefined })
  if (!saved) return
  props.adoptSettings(addressAction.data)
  toast.success(__('Business address saved'))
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
    <Alert v-if="isAddressMissing" class="mt-3" theme="amber" :title="__('Checkout is blocked')" :description="blockedText" />
    <Alert v-else-if="missingText" class="mt-3" theme="amber" :title="missingText" />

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
        <SettingsRow :title="__('GSTIN')" :description="gstinDescription">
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
                :disabled="showsAddressForm"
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
                :disabled="showsAddressForm"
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
            <div v-if="showsAddressForm" class="pb-3.5">
              <form
                ref="addressFormRef"
                class="rounded-5 border border-outline-gray-2 bg-surface-gray-1/50 p-4"
                @submit.prevent="saveAddress"
              >
                <div class="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
                  <h4 class="text-base-medium text-ink-gray-9">
                    {{ isRegistering ? __('Business address') : __('New business address') }}
                  </h4>
                  <p v-if="profileText" class="min-w-0 text-sm text-ink-gray-6" aria-live="polite">{{ profileText }}</p>
                </div>
                <GstAddressFields
                  class="mt-3 max-sm:[&_button]:h-10 max-sm:[&_input]:h-10"
                  :address="addressForm"
                  :states="india.states"
                />
                <div class="mt-4 flex justify-end gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    theme="gray"
                    :label="__('Cancel')"
                    :disabled="isSavingAddress"
                    @click="closeAddressForm"
                  />
                  <Button
                    type="submit"
                    variant="outline"
                    theme="gray"
                    :label="isRegistering ? __('Save GST registration') : __('Save address')"
                    :loading="isSavingAddress"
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
              <div v-if="india.erp_settings?.url" class="border-t border-outline-gray-1 py-2">
                <Button
                  class="-ms-2"
                  variant="ghost"
                  theme="gray"
                  size="sm"
                  icon-right="lucide-arrow-up-right"
                  :label="__('Manage GST settings')"
                  @click="openExternal(india.erp_settings?.url)"
                />
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
