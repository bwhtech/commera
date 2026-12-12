<script setup>
import { computed, ref, watch } from 'vue'
import { useEventListener } from '@vueuse/core'
import { Button, Switch, toast } from 'frappe-ui'
import MenuEntryFields from './MenuEntryFields.vue'
import { emptyEntryForm, linkTarget } from './menuEntryForm'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

const props = defineProps({
  hiddenByParent: { type: Boolean, default: false },
})

const { selected, inspectorDirty, pathTo, mutate } = useNavMenu()

const emit = defineEmits(['remove', 'close'])

const form = ref(emptyEntryForm())
const visible = ref(true)
const saving = ref(false)
const submitted = ref(false)
const touchedLabel = ref(false)
const touchedTarget = ref(false)
let syncing = false

function loadFromSelected() {
  if (!selected.value) return
  syncing = true
  form.value = emptyEntryForm(selected.value)
  visible.value = Boolean(selected.value.visible)
  submitted.value = false
  touchedLabel.value = false
  touchedTarget.value = false
  syncing = false
}

watch(() => selected.value?.name, loadFromSelected, { immediate: true })

// Syncs external row-menu visibility toggles only when the switch was not locally edited.
watch(
  () => selected.value?.visible,
  (nextVisible, prevVisible) => {
    if (selected.value && visible.value === Boolean(prevVisible)) {
      visible.value = Boolean(nextVisible)
    }
  },
)

watch(
  () => form.value.label,
  (next, prev) => {
    if (!syncing && prev !== undefined && next !== prev) touchedLabel.value = true
  },
)

watch(
  () => [form.value.link_type, linkTarget(form.value)],
  (next, prev) => {
    if (syncing || prev === undefined) return
    if (next[0] !== prev[0]) {
      touchedTarget.value = false
    } else if (hasValue(prev[1]) && !hasValue(next[1])) {
      touchedTarget.value = true
    }
  },
)

function hasValue(val) {
  return Array.isArray(val) ? val.length > 0 : Boolean(String(val ?? '').trim())
}

const parentPath = computed(() => {
  if (!selected.value) return ''
  return pathTo(selected.value.name)
    .slice(0, -1)
    .map((node) => node.label)
    .join(' / ')
})

function sameTarget(a, b) {
  if (Array.isArray(a) || Array.isArray(b)) {
    const left = Array.isArray(a) ? a : []
    const right = Array.isArray(b) ? b : []
    return left.length === right.length && left.every((item, index) => item === right[index])
  }
  return (a ?? '') === (b ?? '')
}

const dirty = computed(() => {
  const node = selected.value
  if (!node) return false
  const initial = emptyEntryForm(node)
  return (
    form.value.label.trim() !== initial.label.trim() ||
    form.value.link_type !== initial.link_type ||
    !sameTarget(linkTarget(form.value), linkTarget(initial)) ||
    visible.value !== Boolean(node.visible)
  )
})

watch(dirty, (isDirty) => (inspectorDirty.value = isDirty), { immediate: true })

const missingLabel = computed(() => !form.value.label.trim())
const missingTarget = computed(() => {
  if (!form.value.link_type) return false
  const target = linkTarget(form.value)
  if (Array.isArray(target)) return target.length === 0
  return !String(target ?? '').trim()
})

const labelError = computed(() =>
  (touchedLabel.value || submitted.value) && missingLabel.value ? __('Label is required.') : '',
)
const targetError = computed(() => {
  if (!(touchedTarget.value || submitted.value) || !missingTarget.value) return ''
  return form.value.link_type === 'URL' ? __('URL is required.') : __('Pick a destination for this link.')
})
const canSave = computed(() => !missingLabel.value && !missingTarget.value)

function reset() {
  loadFromSelected()
}

async function save() {
  const node = selected.value
  if (!node || saving.value) return
  submitted.value = true
  if (!canSave.value || !dirty.value) return

  const snapshot = {
    label: form.value.label.trim(),
    link_type: form.value.link_type,
    link_target: linkTarget(form.value),
    visible: visible.value,
  }
  saving.value = true
  try {
    const saved = await mutate('update_node', {
      name: node.name,
      display_name: snapshot.label,
      link_type: snapshot.link_type,
      link_target: snapshot.link_target,
      visible: snapshot.visible ? 1 : 0,
    })
    if (saved) {
      const unchangedDuringSave =
        form.value.label.trim() === snapshot.label &&
        form.value.link_type === snapshot.link_type &&
        sameTarget(linkTarget(form.value), snapshot.link_target) &&
        visible.value === snapshot.visible
      if (unchangedDuringSave) loadFromSelected()
      toast.success(__('Menu entry saved'))
    }
  } finally {
    saving.value = false
  }
}

useEventListener(window, 'keydown', (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's' && selected.value) {
    if (document.querySelector('[role="dialog"], [role="menu"], [role="listbox"]')) return
    event.preventDefault()
    save()
  }
})

useEventListener(window, 'beforeunload', (event) => {
  if (dirty.value) event.preventDefault()
})
</script>

<template>
  <div v-if="selected" class="flex flex-1 flex-col lg:min-h-0">
    <div class="hidden h-14 shrink-0 items-center justify-between gap-2 border-b border-outline-gray-1 px-5 lg:flex">
      <div class="min-w-0 flex-1">
        <p v-if="parentPath" class="truncate text-xs text-ink-gray-6">
          <bdi>{{ parentPath }}</bdi>
        </p>
        <h2 class="truncate text-base-semibold text-ink-gray-9">
          <bdi>{{ form.label.trim() || selected.label }}</bdi>
        </h2>
      </div>
      <Button
        variant="ghost"
        icon="lucide-x"
        class="shrink-0"
        :aria-label="__('Close')"
        @click="emit('close')"
      />
    </div>

    <form id="nav-entry-form" class="flex flex-1 flex-col lg:min-h-0" @submit.prevent="save">
      <div v-scroll-fade class="flex-1 space-y-5 overflow-y-auto px-4 pb-8 pt-5 sm:px-5 lg:min-h-0">
        <MenuEntryFields v-model="form" :entry="selected" :label-error="labelError" :target-error="targetError" />

        <div
          v-if="selected.href"
          class="rounded-5 bg-surface-gray-1 px-3 py-2 transition-opacity duration-150"
          :class="{ 'opacity-60': dirty }"
        >
          <div class="flex items-center justify-between gap-2">
            <p class="text-xs text-ink-gray-6">{{ __('Storefront link') }}</p>
            <span v-if="dirty" class="text-xs text-ink-gray-6">{{ __('Updates on save') }}</span>
          </div>
          <p class="mt-0.5 truncate font-mono text-xs text-ink-gray-7" dir="ltr" :title="selected.href">
            {{ selected.href }}
          </p>
        </div>

        <div class="space-y-2 border-t border-outline-gray-1 pt-4">
          <Switch
            v-model="visible"
            :label="__('Show in menu')"
            :description="__('Hidden entries and anything nested inside them stay off your store.')"
          />
          <p v-if="props.hiddenByParent && visible" class="text-p-sm text-ink-gray-6">
            {{ __('Hidden right now because a parent section is hidden.') }}
          </p>
        </div>
      </div>

      <div
        class="sticky bottom-0 mt-auto flex shrink-0 items-center justify-between gap-2 border-t border-outline-gray-1 bg-surface-base px-4 py-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:px-5 lg:static lg:pb-3"
      >
        <Button
          variant="ghost"
          theme="red"
          icon-left="lucide-trash-2"
          class="-ms-2 max-sm:h-10"
          :label="__('Delete')"
          @click="emit('remove', selected)"
        />
        <div class="flex items-center gap-2">
          <Transition name="commera-fade">
            <Button
              v-if="dirty"
              variant="subtle"
              theme="gray"
              class="max-sm:h-10"
              :label="__('Discard')"
              :disabled="saving"
              @click="reset"
            />
          </Transition>
          <Button
            type="submit"
            variant="solid"
            theme="gray"
            class="max-sm:h-10"
            :label="__('Save')"
            :disabled="!dirty"
            :loading="saving"
          />
        </div>
      </div>
    </form>
  </div>
</template>
