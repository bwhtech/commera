<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Alert, Badge, Button, Dialog, FormControl, Switch, TextInput, toast } from 'frappe-ui'
import HsnPicker from './product/HsnPicker.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { bootValue } from '../data/boot'
import { moneyIn, symbolFor } from '../data/format'
import { DEFAULT_DENOMINATIONS, parseDenominationsDraft } from '../data/giftCards'
import { __ } from '../data/translation'
import { productRoute } from '../ia/routes'

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['created'])

const router = useRouter()
const storeCurrency = bootValue('currency', 'INR')
const currencySymbol = computed(() => symbolFor(storeCurrency))

const title = ref('')
const denominations = ref([])
const expiryDays = ref('')
const publish = ref(false)
const titleError = ref('')
const denominationsError = ref('')
const createdProduct = ref(null)

// Null until the merchant picks a code; the server's default applies until then.
const pickedHsn = ref(null)
const hsnError = ref('')

const defaults = useAdminRead('gift_cards.get_gift_card_product_defaults', { immediate: false, quiet: true })
const showHsn = computed(() => Boolean(defaults.data?.show_hsn))
const hsnRequired = computed(() => Boolean(defaults.data?.hsn_required))
const hsnCode = computed(() => pickedHsn.value ?? defaults.data?.gst_hsn_code ?? '')

function pickHsn(value) {
  pickedHsn.value = value
  hsnError.value = ''
}

const createAction = useAdminAction('gift_cards.create_gift_card_product')

const dialogTitle = computed(() =>
  createdProduct.value ? __('Gift card product created') : __('Create gift card product'),
)

function resetForm() {
  title.value = ''
  denominations.value = DEFAULT_DENOMINATIONS.map((value) => String(value))
  expiryDays.value = ''
  publish.value = false
  titleError.value = ''
  denominationsError.value = ''
  pickedHsn.value = null
  hsnError.value = ''
  createdProduct.value = null
}

watch(open, (isOpen) => {
  if (!isOpen) return
  resetForm()
  defaults.reload()
}, { immediate: true })

function addDenomination() {
  denominations.value = [...denominations.value, '']
}

function removeDenomination(index) {
  denominations.value = denominations.value.filter((_row, idx) => idx !== index)
}

async function submit() {
  if (createAction.loading) return
  titleError.value = ''
  denominationsError.value = ''

  const cleanTitle = title.value.trim()
  if (!cleanTitle) {
    titleError.value = __('Enter a product title.')
  }
  const parsed = parseDenominationsDraft(denominations.value)
  if (parsed.error) {
    denominationsError.value = parsed.error
  }
  hsnError.value = showHsn.value && hsnRequired.value && !hsnCode.value ? __('Select an HSN / SAC code.') : ''
  if (titleError.value || denominationsError.value || hsnError.value) return

  const payload = {
    title: cleanTitle,
    denominations: JSON.stringify(parsed.amounts),
    expiry_days: expiryDays.value !== '' ? Number(expiryDays.value) : undefined,
    publish: publish.value ? 1 : 0,
    gst_hsn_code: hsnCode.value || undefined,
  }
  const ok = await trySubmit(createAction, payload)
  if (!ok || !createAction.data) return

  createdProduct.value = createAction.data
  toast.success(__('Gift card product created'))
  emit('created', createAction.data)
}

function openProduct() {
  const itemTemplate = createdProduct.value?.item_template
  open.value = false
  if (itemTemplate) router.push(productRoute(itemTemplate))
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="md" :dismissible="!createAction.loading">
    <template #default>
      <div v-if="createdProduct" class="space-y-4">
        <Alert
          theme="green"
          :title="__('{0} is ready', [createdProduct.item_template])"
          :description="
            createdProduct.is_published
              ? __('Published to your storefront with tax-exempt liability accounting configured.')
              : __('Saved as a draft with tax-exempt liability accounting configured. Publish it whenever you are ready.')
          "
        />

        <div>
          <p class="text-xs font-medium text-ink-gray-6">{{ __('Denominations') }}</p>
          <div class="mt-2 flex flex-wrap gap-1.5">
            <Badge
              v-for="variant in createdProduct.variants ?? []"
              :key="variant.item_code"
              :label="moneyIn(variant.amount, storeCurrency)"
              theme="gray"
              variant="subtle"
            />
          </div>
        </div>
      </div>

      <form v-else id="create-gc-product-form" class="space-y-4" @submit.prevent="submit">
        <FormControl
          v-model="title"
          type="text"
          required
          :label="__('Title')"
          :placeholder="__('Store Gift Card')"
          :error="titleError"
        />

        <div class="space-y-2">
          <div class="flex items-center justify-between gap-2">
            <label class="text-xs font-medium text-ink-gray-6">{{ __('Denominations') }}</label>
            <Button
              variant="ghost"
              size="sm"
              icon-left="lucide-plus"
              :label="__('Add denomination')"
              @click="addDenomination"
            />
          </div>

          <div class="space-y-2">
            <div v-for="(_row, index) in denominations" :key="index" class="flex items-center gap-2">
              <TextInput
                v-model="denominations[index]"
                class="min-w-0 flex-1"
                type="number"
                min="0.01"
                step="0.01"
                :aria-label="__('Denomination {0}', [index + 1])"
                :placeholder="__('Amount')"
              >
                <template v-if="currencySymbol" #prefix>
                  <span class="text-sm text-ink-gray-5">{{ currencySymbol }}</span>
                </template>
              </TextInput>
              <Button
                v-if="denominations.length > 1"
                variant="ghost"
                size="sm"
                icon="lucide-trash-2"
                :aria-label="__('Remove denomination')"
                @click="removeDenomination(index)"
              />
            </div>
          </div>

          <p v-if="denominationsError" class="text-xs text-ink-red-7">{{ denominationsError }}</p>
          <p v-else class="text-xs text-ink-gray-5">
            {{ __('Shoppers choose from these fixed values. Non-stock and 0% tax settings are applied automatically.') }}
          </p>
        </div>

        <HsnPicker
          v-if="showHsn"
          :model-value="hsnCode"
          :label-text="hsnCode === defaults.data?.gst_hsn_code ? defaults.data?.gst_hsn_label : ''"
          :hint="title"
          :required="hsnRequired"
          :error="hsnError"
          fill
          @update:model-value="pickHsn"
        />

        <FormControl
          v-model="expiryDays"
          type="number"
          min="0"
          :label="__('Expiration override in days (optional)')"
          :placeholder="__('Use store default')"
          :description="__('Leave blank or 0 to follow your store default expiration policy.')"
        />

        <div class="flex items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-3.5 py-3">
          <div>
            <p class="text-sm font-medium text-ink-gray-8">{{ __('Publish on storefront') }}</p>
            <p class="text-xs text-ink-gray-5">
              {{ __('Make this gift card product immediately visible to shoppers.') }}
            </p>
          </div>
          <Switch size="sm" :aria-label="__('Publish on storefront')" v-model="publish" />
        </div>
      </form>
    </template>

    <template #actions>
      <div v-if="createdProduct" class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Done')"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          icon-right="lucide-arrow-right"
          :label="__('View product')"
          @click="openProduct"
        />
      </div>

      <div v-else class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Cancel')"
          :disabled="createAction.loading"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          type="submit"
          form="create-gc-product-form"
          :label="__('Create product')"
          :loading="createAction.loading"
          :disabled="createAction.loading"
        />
      </div>
    </template>
  </Dialog>
</template>
