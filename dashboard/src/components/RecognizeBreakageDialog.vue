<script setup>
import { computed, ref, watch } from 'vue'
import { Alert, Button, DatePicker, Dialog, Skeleton, Textarea, toast } from 'frappe-ui'
import StatusBadge from './StatusBadge.vue'
import { trySubmit, useAdminAction, useAdminRead } from '../data/api'
import { erpnextLink } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { count, moneyIn, shortDate } from '../data/format'
import { compactMaskedCode, giftCardStatusKey } from '../data/giftCards'
import { __ } from '../data/translation'

const props = defineProps({
  giftCard: { type: Object, default: null },
})

const open = defineModel('open', { type: Boolean, required: true })
const emit = defineEmits(['recognized'])

const asOfDate = ref('')
const note = ref('')
const recognizedResult = ref(null)

const isSingleCard = computed(() => Boolean(props.giftCard?.name))

const previewRequest = useAdminRead('gift_cards.preview_breakage', {
  immediate: false,
  quiet: true,
  params: () => {
    if (isSingleCard.value) return { gift_cards: JSON.stringify([props.giftCard.name]) }
    return asOfDate.value ? { as_of_date: asOfDate.value } : {}
  },
})
const recognizeAction = useAdminAction('gift_cards.recognize_breakage')

const preview = computed(() => previewRequest.data ?? null)
const eligibleCards = computed(() => preview.value?.gift_cards ?? [])
const recognizedEntries = computed(() => {
  const result = recognizedResult.value
  if (!result) return []
  if (result.journal_entries?.length) return result.journal_entries
  return result.journal_entry ? [result.journal_entry] : []
})
const canSubmit = computed(
  () => !previewRequest.loading && !recognizeAction.loading && eligibleCards.value.length > 0,
)

const dialogTitle = computed(() => {
  if (recognizedResult.value) {
    return recognizedResult.value.recognized_count > 0
      ? __('Breakage recognized')
      : __('No breakage recognized')
  }
  return isSingleCard.value
    ? __('Recognize breakage for {0}', [compactMaskedCode(props.giftCard)])
    : __('Recognize breakage')
})

function loadPreview() {
  previewRequest.fetch()
}

watch(open, (isOpen) => {
  if (isOpen) {
    asOfDate.value = ''
    note.value = ''
    recognizedResult.value = null
    loadPreview()
  }
})

watch(asOfDate, () => {
  if (open.value && !isSingleCard.value && !recognizedResult.value) {
    loadPreview()
  }
})

async function submit() {
  if (!canSubmit.value) return
  const payload = {
    note: note.value.trim() || undefined,
  }
  if (isSingleCard.value) {
    payload.gift_cards = [props.giftCard.name]
  } else if (asOfDate.value) {
    payload.as_of_date = asOfDate.value
  }

  const ok = await trySubmit(recognizeAction, payload)
  if (!ok || !recognizeAction.data) return

  recognizedResult.value = recognizeAction.data
  if (recognizeAction.data.recognized_count > 0) {
    const amount = moneyIn(recognizeAction.data.total_breakage, recognizeAction.data.currency)
    toast.success(
      recognizeAction.data.recognized_count === 1
        ? __('Recognized {0} on 1 gift card', [amount])
        : __('Recognized {0} across {1} gift cards', [amount, count(recognizeAction.data.recognized_count)]),
    )
    emit('recognized', recognizeAction.data)
  }
}
</script>

<template>
  <Dialog v-model:open="open" :title="dialogTitle" size="lg" :dismissible="!recognizeAction.loading">
    <template #default>
      <div v-if="recognizedResult" class="space-y-4">
        <Alert
          v-if="recognizedResult.recognized_count > 0"
          theme="green"
          :title="
            recognizedResult.recognized_count === 1
              ? __('1 gift card closed and posted to breakage income')
              : __('{0} gift cards closed and posted to breakage income', [count(recognizedResult.recognized_count)])
          "
          :description="__('Remaining balances were zeroed out, expired cards were permanently disabled, and breakage income was posted.')"
        />
        <Alert
          v-else
          theme="gray"
          :title="__('No gift cards were closed')"
          :description="__('No eligible gift cards remained to recognize.')"
        />

        <dl
          v-if="recognizedResult.recognized_count > 0"
          class="divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1 px-4 text-sm"
        >
          <div class="flex items-start justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">{{ __('Total breakage recognized') }}</dt>
            <dd class="text-end">
              <p class="font-medium tabular-nums text-ink-gray-9">
                {{ moneyIn(recognizedResult.total_breakage, recognizedResult.currency) }}
              </p>
              <p v-if="recognizedResult.unconverted_currencies?.length" class="mt-0.5 text-xs text-ink-gray-5">
                {{ __('Excludes {0} (no exchange rate to {1}).', [recognizedResult.unconverted_currencies.join(', '), recognizedResult.currency]) }}
              </p>
            </dd>
          </div>
          <div v-if="recognizedEntries.length" class="flex items-start justify-between gap-3 py-2.5">
            <dt class="text-ink-gray-6">
              {{ recognizedEntries.length === 1 ? __('Accounting entry') : __('Accounting entries') }}
            </dt>
            <dd class="flex flex-wrap justify-end gap-x-3 gap-y-1">
              <a
                v-for="entry in recognizedEntries"
                :key="entry"
                :href="erpnextLink('Journal Entry', entry)"
                target="_blank"
                rel="noopener"
                class="inline-flex items-center gap-1 font-medium text-ink-gray-9 hover:underline"
              >
                <span>{{ entry }}</span>
                <span class="lucide-arrow-up-right size-3.5 text-ink-gray-5" aria-hidden="true" />
              </a>
            </dd>
          </div>
        </dl>
      </div>

      <div v-else class="space-y-4">
        <div v-if="!isSingleCard" class="sm:w-72">
          <DatePicker
            v-model="asOfDate"
            :label="__('As of date (optional)')"
            :description="__('Include expired or disabled cards up to this date. Leave blank to include all eligible cards.')"
          />
        </div>

        <div v-if="previewRequest.loading" class="space-y-3">
          <Skeleton class="h-16 w-full rounded-5" />
          <Skeleton class="h-32 w-full rounded-5" />
        </div>

        <Alert
          v-else-if="previewRequest.error"
          theme="red"
          :title="__('Could not preview eligible breakage')"
          :description="errorMessage(previewRequest.error)"
        >
          <template #actions>
            <Button
              variant="subtle"
              theme="gray"
              size="sm"
              :label="__('Try again')"
              @click="loadPreview"
            />
          </template>
        </Alert>

        <template v-else-if="preview">
          <div class="grid gap-3 sm:grid-cols-2">
            <div class="rounded-5 border border-outline-gray-1 p-3.5">
              <p class="text-xs text-ink-gray-5">{{ __('Eligible cards') }}</p>
              <p class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
                {{ count(preview.eligible_count) }}
              </p>
            </div>
            <div class="rounded-5 border border-outline-gray-1 p-3.5">
              <p class="text-xs text-ink-gray-5">{{ __('Total breakage amount') }}</p>
              <p class="mt-1 text-xl font-semibold tabular-nums text-ink-gray-9">
                {{ moneyIn(preview.total_breakage, preview.currency) }}
              </p>
              <p v-if="preview.unconverted_currencies?.length" class="mt-1 text-xs text-ink-gray-5">
                {{ __('Excludes {0} (no exchange rate to {1}).', [preview.unconverted_currencies.join(', '), preview.currency]) }}
              </p>
            </div>
          </div>

          <div
            v-if="preview.liability_account || preview.breakage_income_account"
            class="rounded-5 border border-outline-gray-1 bg-surface-gray-1 px-3.5 py-2.5 text-xs text-ink-gray-6"
          >
            <p>
              {{ __('Debit: {0}', [preview.liability_account || __('Gift Card Liability')]) }}
              ·
              {{ __('Credit: {0}', [preview.breakage_income_account || __('Gift Card Breakage Income')]) }}
            </p>
          </div>

          <div v-if="eligibleCards.length" class="overflow-hidden rounded-5 border border-outline-gray-1">
            <div class="max-h-56 overflow-y-auto">
              <table class="w-full text-sm">
                <thead class="border-b border-outline-gray-1 bg-surface-gray-1 text-xs font-medium text-ink-gray-6">
                  <tr>
                    <th class="px-3.5 py-2 text-start font-medium">{{ __('Gift card') }}</th>
                    <th class="px-3.5 py-2 text-start font-medium">{{ __('Status') }}</th>
                    <th class="px-3.5 py-2 text-start font-medium">{{ __('Date') }}</th>
                    <th class="px-3.5 py-2 text-end font-medium">{{ __('Balance') }}</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-outline-gray-1">
                  <tr v-for="card in eligibleCards" :key="card.name">
                    <td class="px-3.5 py-2">
                      <p class="font-medium tabular-nums text-ink-gray-9" dir="ltr">{{ compactMaskedCode(card) }}</p>
                      <p class="text-xs text-ink-gray-5">{{ card.name }}</p>
                    </td>
                    <td class="px-3.5 py-2">
                      <StatusBadge :status="giftCardStatusKey(card.status)" />
                    </td>
                    <td class="whitespace-nowrap px-3.5 py-2 tabular-nums text-ink-gray-6">
                      {{ shortDate(card.expires_on || card.disabled_at || card.creation) }}
                    </td>
                    <td class="whitespace-nowrap px-3.5 py-2 text-end font-medium tabular-nums text-ink-gray-9">
                      {{ moneyIn(card.balance, card.currency) }}
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <Alert
            v-else
            theme="gray"
            :title="__('No eligible gift cards')"
            :description="__('Only expired or disabled cards with a remaining unreserved balance and no prior breakage entry are eligible.')"
          />

          <Textarea
            v-if="eligibleCards.length"
            v-model="note"
            :rows="2"
            :label="__('Accounting note (optional)')"
            :placeholder="__('e.g. Q4 expired gift card breakage recognition')"
          />

          <Alert
            v-if="eligibleCards.length"
            theme="amber"
            :title="__('This posts accounting entries and cannot be undone')"
            :description="__('Remaining balances will be zeroed out, expired cards will be permanently disabled and can no longer be reactivated, and an accounting entry will be posted for each currency.')"
          />
        </template>
      </div>
    </template>

    <template #actions>
      <div v-if="recognizedResult" class="flex justify-end">
        <Button variant="solid" theme="gray" :label="__('Done')" @click="open = false" />
      </div>

      <div v-else class="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :label="__('Cancel')"
          :disabled="recognizeAction.loading"
          @click="open = false"
        />
        <Button
          class="w-full sm:w-auto"
          variant="solid"
          theme="gray"
          :label="__('Recognize breakage')"
          :loading="recognizeAction.loading"
          :disabled="!canSubmit"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
