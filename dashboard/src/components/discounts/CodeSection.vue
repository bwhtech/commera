<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { Button, FormControl, TabButtons, TextInput, toast } from 'frappe-ui'
import FormDialog from '../FormDialog.vue'
import FormSection from '../FormSection.vue'
import NumberField from './NumberField.vue'
import { codesDownloadUrl, createCodes } from '../../data/discounts'
import { count } from '../../data/format'
import { __ } from '../../data/translation'
import { useIsMobile } from '../../utils/useIsMobile'

const discount = defineModel('discount', { type: Object, required: true })
const props = defineProps({
  errors: { type: Object, default: () => ({}) },
  // A saved code discount keeps its codes, so it cannot become an automatic one.
  methodLocked: { type: Boolean, default: false },
  savedCode: { type: String, default: '' },
})
const emit = defineEmits(['codes-created'])

const codeDescription = computed(() => {
  if (props.errors.code) return undefined
  if (discount.value.name && props.savedCode) {
    return __('Changing this stops {0} from working at checkout as soon as you save.', [props.savedCode])
  }
  return __('Shoppers type this at checkout.')
})

const METHODS = [
  { label: __('Discount code'), value: 'Code' },
  { label: __('Automatic'), value: 'Automatic' },
]
const CODE_LETTERS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'

const isMobile = useIsMobile()
const section = ref(null)

// A new discount starts at its code; a phone waits for a tap, so its keyboard does not cover the form.
onMounted(async () => {
  if (discount.value.name || isMobile.value) return
  await nextTick()
  section.value?.querySelector('input:not([type=radio])')?.focus({ preventScroll: true })
})

function generateCode() {
  const randomValues = crypto.getRandomValues(new Uint32Array(8))
  discount.value.code = Array.from(randomValues, (value) => CODE_LETTERS[value % CODE_LETTERS.length]).join('')
}

const generating = ref(false)
const bulk = ref({ count: 100, prefix: '' })
const creatingCodes = ref(false)

async function generateBulk() {
  creatingCodes.value = true
  try {
    const result = await createCodes(discount.value.name, bulk.value.count, bulk.value.prefix)
    if (!result) return
    if (result.queued) toast.success(__('Making {0} codes. Reload in a minute to download them.', [count(result.queued)]))
    else toast.success(result.created === 1 ? __('1 code created') : __('{0} codes created', [count(result.created)]))
    emit('codes-created', result.created)
    generating.value = false
  } finally {
    creatingCodes.value = false
  }
}
</script>

<template>
  <div ref="section">
    <FormSection :title="methodLocked ? __('Discount code') : __('How shoppers get it')">
      <div class="space-y-4">
        <TabButtons v-if="!methodLocked" v-model="discount.method" size="sm" :options="METHODS" :aria-label="__('How shoppers get it')" />

        <div v-if="discount.method === 'Code'" class="flex items-start gap-2">
          <TextInput
            v-model="discount.code"
            class="min-w-0 flex-1 sm:max-w-[calc(50%-0.5rem)] [&_input:not(:placeholder-shown)]:uppercase"
            autocapitalize="characters"
            autocomplete="off"
            spellcheck="false"
            :label="__('Code')"
            :placeholder="__('Such as {0}', ['WELCOME10'])"
            :description="codeDescription"
            :error="errors.code"
            @blur="discount.code = discount.code?.trim().toUpperCase()"
          />
          <!-- Level with the field, under its label. -->
          <!-- Not on a saved code: one tap would swap the code shoppers already have for random letters. -->
          <Button v-if="!discount.name" class="mt-[1.375rem] shrink-0" :label="__('Generate')" icon-left="lucide-dices" @click="generateCode" />
        </div>
        <FormControl
          v-else
          v-model="discount.title"
          :label="__('Name')"
          :placeholder="__('Such as {0}', [__('Diwali sale')])"
          :description="errors.title ? undefined : __('Shoppers see this in the cart and at checkout.')"
          :error="errors.title"
        />

        <div
          v-if="discount.method === 'Code' && discount.name"
          class="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 border-t border-outline-gray-1 pt-4"
        >
          <div class="min-w-0">
            <p class="text-base text-ink-gray-8">{{ __('Unique codes') }}</p>
            <p class="mt-0.5 text-p-sm tabular-nums text-ink-gray-6">
              {{
                discount.generated_codes
                  ? __('{0} of {1} used', [count(discount.generated_codes_used), count(discount.generated_codes)])
                  : __('One-time codes with the same rules, one per person.')
              }}
            </p>
          </div>
          <div class="flex gap-2">
            <Button v-if="discount.generated_codes" variant="ghost" icon-left="lucide-download" :label="__('Download')" :link="codesDownloadUrl(discount.name)" />
            <Button :label="discount.generated_codes ? __('Generate more') : __('Generate codes')" @click="generating = true" />
          </div>
        </div>
      </div>
    </FormSection>

    <FormDialog
      v-model:open="generating"
      size="sm"
      as-form
      :title="__('Generate unique codes')"
      :primary-label="__('Generate codes')"
      :primary-disabled="!(bulk.count > 0 && bulk.count <= 5000)"
      :loading="creatingCodes"
      @submit="generateBulk"
    >
      <div class="space-y-4">
        <NumberField v-model="bulk.count" whole :label="__('How many')" :description="__('Up to 5,000 at a time.')" />
        <FormControl
          v-model="bulk.prefix"
          class="[&_input:not(:placeholder-shown)]:uppercase"
          autocapitalize="characters"
          autocomplete="off"
          spellcheck="false"
          :label="__('Starts with')"
          :placeholder="__('Such as {0}', ['RIYA-'])"
          :description="__('Eight random letters follow it.')"
        />
      </div>
    </FormDialog>
  </div>
</template>
