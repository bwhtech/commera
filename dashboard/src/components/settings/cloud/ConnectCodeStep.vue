<script setup>
import { computed, ref, useId, watch } from 'vue'
import { Button, Spinner } from 'frappe-ui'
import CodeField from '../../CodeField.vue'
import ConnectStep from './ConnectStep.vue'
import { __ } from '../../../data/translation'
import { CODE_LENGTH } from '../../../utils/oneTimeCode'

const props = defineProps({
  email: { type: String, required: true },
  error: { type: String, default: '' },
  // The code itself was refused, and not the request that carried it.
  isRefused: { type: Boolean, default: false },
  canRetry: { type: Boolean, default: false },
  isChecking: { type: Boolean, default: false },
  isSending: { type: Boolean, default: false },
  hasResent: { type: Boolean, default: false },
  secondsToResend: { type: Number, default: 0 },
})

const emit = defineEmits(['submit', 'edit', 'resend'])
const code = defineModel({ type: String, required: true })

const field = ref(null)
const statusId = useId()
const isShort = ref(false)
const problem = computed(() => (isShort.value ? __('Enter all {0} digits.', [CODE_LENGTH]) : props.error))
const [sentBefore, sentAfter] = __('Enter the code we sent to {0}.').split('{0}')

watch(code, (digits) => {
  isShort.value = false
  if (digits) emit('edit')
})

// A button that waits is disabled and drops the focus, so the field takes it, and the phone keeps its keyboard.
function submit() {
  field.value.focus()
  if (props.isChecking || props.isSending) return
  isShort.value = code.value.length < CODE_LENGTH
  if (!isShort.value) emit('submit')
}

function resend() {
  field.value.focus()
  isShort.value = false
  emit('resend')
}

defineExpose({ focus: () => field.value.focus() })
</script>

<template>
  <ConnectStep :title="__('Check your email')" :status="problem" @submit="submit">
    <template #description>
      {{ sentBefore }}<bdi class="font-medium text-ink-gray-8">{{ email }}</bdi>{{ sentAfter }}
    </template>

    <div>
      <CodeField
        ref="field"
        v-model="code"
        :label="__('6-digit code')"
        :invalid="isRefused || isShort"
        :is-refused="isRefused"
        :readonly="isChecking || isSending"
        :described-by="statusId"
        @complete="submit"
        @unclear="isShort = true"
      />
      <!-- One line that is always there, so no message moves the buttons. -->
      <div :id="statusId" class="mt-2.5 flex min-h-5 items-center gap-2 text-base leading-5 text-ink-gray-6" aria-live="polite">
        <template v-if="isChecking"><Spinner class="size-4 motion-reduce:hidden" /> {{ __('Checking the code…') }}</template>
        <template v-else-if="problem">
          <span class="text-ink-red-7">{{ problem }}</span>
          <Button v-if="canRetry" class="touch-target -my-1 shrink-0" type="submit" :label="__('Try again')" />
        </template>
        <template v-else-if="hasResent">{{ __('We sent a new code.') }}</template>
      </div>
    </div>

    <!-- The wait is text and not a disabled button, whose gray is too pale to read. -->
    <p v-if="secondsToResend" class="-mt-2 flex h-7 items-center text-base tabular-nums text-ink-gray-6">
      {{ __('Send a new code in {0}s', [secondsToResend]) }}
    </p>
    <Button
      v-else
      class="touch-target -ms-2 -mt-2 self-start"
      variant="ghost"
      :label="__('Send a new code')"
      :disabled="isChecking"
      :loading="isSending"
      @click="resend"
    />
  </ConnectStep>
</template>
