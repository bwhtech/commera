<script setup>
import { nextTick, ref } from 'vue'
import { Button, FormControl } from 'frappe-ui'
import ConnectStep from './ConnectStep.vue'
import { __ } from '../../../data/translation'

const props = defineProps({
  error: { type: String, default: '' },
  // This address already has a code, or is verified.
  isSameEmail: { type: Boolean, default: false },
  loading: { type: Boolean, default: false },
})

const emit = defineEmits(['submit', 'edit'])
const email = defineModel({ type: String, required: true })

const EMAIL_SHAPE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
const step = ref(null)
const problem = ref('')

async function submit() {
  if (props.loading) return
  problem.value = EMAIL_SHAPE.test(email.value.trim()) ? '' : __('Enter a full email address, such as name@example.com.')
  await nextTick()
  // The button waits disabled, so the field holds the focus, and the phone keeps its keyboard.
  step.value.focus()
  if (!problem.value) emit('submit')
}

function clearProblem() {
  problem.value = ''
  emit('edit')
}

defineExpose({ focus: () => step.value.focus() })
</script>

<template>
  <ConnectStep ref="step" :title="__('Enter your email')" :status="error" @submit="submit">
    <template #description>
      {{ isSameEmail ? __('Continue with this email, or enter another one.') : __('We email you a 6-digit code. No password needed.') }}
    </template>

    <FormControl
      v-model="email"
      class="max-sm:[&_input]:h-11"
      type="email"
      size="md"
      dir="ltr"
      autocomplete="email"
      autocapitalize="none"
      :enterkeyhint="isSameEmail ? 'next' : 'send'"
      :label="__('Email')"
      :error="problem"
      :readonly="loading"
      @update:model-value="clearProblem"
    />
    <div>
      <Button
        class="max-sm:h-11 max-sm:w-full"
        type="submit"
        variant="solid"
        size="md"
        :label="isSameEmail ? __('Continue') : __('Send code')"
        :loading="loading"
      />
      <!-- A refused request says nothing about the address, so the field stays neutral. -->
      <p class="mt-2.5 min-h-5 text-pretty text-base leading-5 text-ink-red-7" aria-live="polite">{{ error }}</p>
    </div>
  </ConnectStep>
</template>
