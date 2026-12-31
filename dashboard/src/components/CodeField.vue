<script setup>
import { computed, nextTick, ref } from 'vue'
import { CODE_LENGTH, findCode, isPartOfCode, toDigits } from '../utils/oneTimeCode'

const props = defineProps({
  label: { type: String, required: true },
  invalid: { type: Boolean, default: false },
  // The server refused this code: only this shakes the cells.
  isRefused: { type: Boolean, default: false },
  // The check runs: the digits stay, and so does the focus, which `disabled` would drop.
  readonly: { type: Boolean, default: false },
  describedBy: { type: String, default: undefined },
})

const emit = defineEmits(['complete', 'unclear'])
const code = defineModel({ type: String, default: '' })

const input = ref(null)
const isFocused = ref(false)
const isAllSelected = ref(false)

const cells = computed(() => Array.from({ length: CODE_LENGTH }, (_, index) => code.value[index] ?? ''))
const activeCell = computed(() => (isFocused.value && !props.readonly ? Math.min(code.value.length, CODE_LENGTH - 1) : -1))

function setCode(text) {
  const digits = toDigits(text)
  input.value.value = digits
  if (digits === code.value) return
  code.value = digits
  // The parent holds the last digit only after this tick.
  if (digits.length === CODE_LENGTH) nextTick(() => emit('complete'))
}

// A pasted code replaces what is there, and may sit in a sentence. Other text is no code, so nothing is guessed.
function onPaste(event) {
  if (props.readonly) return
  const pasted = event.clipboardData.getData('text')
  if (isPartOfCode(pasted)) return
  event.preventDefault()
  const found = findCode(pasted)
  if (found) setCode(found)
  else emit('unclear')
}

// The digits show in the cells, so the hidden caret has one place to be: the end.
function syncSelection() {
  const { selectionStart, selectionEnd, value } = input.value
  isAllSelected.value = selectionEnd > selectionStart
  if (!isAllSelected.value && selectionEnd !== value.length) input.value.setSelectionRange(value.length, value.length)
}

defineExpose({ focus: () => input.value?.focus() })
</script>

<template>
  <!-- One real input under six drawn cells: paste, autofill, and screen readers meet a normal field. -->
  <div class="relative w-full max-w-[19.5rem]" dir="ltr">
    <div class="flex gap-2" :class="{ 'code-refused': isRefused }" aria-hidden="true">
      <span
        v-for="(digit, index) in cells"
        :key="index"
        class="grid h-12 min-w-0 flex-1 place-items-center rounded-5 border text-xl font-medium tabular-nums transition-colors duration-150 [&:nth-child(4)]:ms-2"
        :class="[
          invalid
            ? index === activeCell ? 'border-outline-red-6 shadow-sm' : 'border-outline-red-4'
            : index === activeCell
              ? 'border-outline-gray-5 shadow-sm'
              : 'border-[--surface-gray-2]',
          isAllSelected && digit ? 'bg-surface-gray-4' : index === activeCell ? 'bg-surface-base' : 'bg-surface-gray-2',
          readonly ? 'text-ink-gray-6' : 'text-ink-gray-9',
        ]"
      >
        <template v-if="digit">{{ digit }}</template>
        <span v-else-if="index === activeCell" class="code-caret h-5 w-px bg-surface-gray-10" />
      </span>
    </div>
    <input
      ref="input"
      class="absolute inset-0 size-full cursor-text opacity-0"
      type="text"
      inputmode="numeric"
      autocomplete="one-time-code"
      enterkeyhint="done"
      :value="code"
      :readonly="readonly"
      :aria-label="label"
      :aria-invalid="invalid || undefined"
      :aria-describedby="describedBy"
      @input="setCode($event.target.value)"
      @paste="onPaste"
      @select="syncSelection"
      @keyup="syncSelection"
      @pointerup="syncSelection"
      @focus="isFocused = true"
      @blur="isFocused = isAllSelected = false"
    />
  </div>
</template>

<style scoped>
.code-caret {
  animation: code-caret 1.1s steps(1) infinite;
}

@keyframes code-caret {
  50% {
    opacity: 0;
  }
}

@media (prefers-reduced-motion: no-preference) {
  .code-refused {
    animation: code-refused 280ms theme('transitionTimingFunction.out-strong');
  }
}

@media (prefers-reduced-motion: reduce) {
  .code-caret {
    animation: none;
  }
}

@keyframes code-refused {
  20% {
    transform: translateX(-6px);
  }
  45% {
    transform: translateX(5px);
  }
  70% {
    transform: translateX(-2px);
  }
}
</style>
