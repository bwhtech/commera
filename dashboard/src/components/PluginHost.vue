<script setup>
import { computed, onErrorCaptured, provide, ref, shallowRef, toRef } from 'vue'
import { useRouter } from 'vue-router'
import { toast } from 'frappe-ui'
import { __, PLUGIN_CONTEXT } from '../plugin-api/context'
import { errorMessage } from '../data/errors'
import EmptyState from './EmptyState.vue'
import { appLocation, openPluginSettings } from '../ia/plugins'

const props = defineProps({
  entry: { type: Object, required: true },
  path: { type: String, default: '' },
  query: { type: Object, default: () => ({}) },
  // The record a card or an action sits on, as { doctype, name }.
  record: { type: Object, default: null },
  compact: { type: Boolean, default: true },
})

const emit = defineEmits(['reload', 'failed', 'ready'])

const router = useRouter()
const label = computed(() => props.entry.label || props.entry.app)
const failedTitle = computed(() => __("{0} couldn't load", [label.value]))
const failure = ref(null)

function fail(error) {
  if (typeof error === 'string') {
    failure.value = error
  } else if (/Failed to fetch dynamically imported module|Importing a module script failed/i.test(error?.message ?? '')) {
    failure.value = __('Could not load this plugin. Check your connection and reload the page.')
  } else if (error instanceof TypeError || error instanceof ReferenceError || error instanceof SyntaxError) {
    failure.value = __('This plugin ran into an unexpected error. Reload the page or check its settings.')
  } else {
    failure.value = errorMessage(error, __('This plugin ran into an unexpected error. Reload the page or check its settings.'))
  }
  emit('failed')
  console.error(`[commera plugin ${props.entry.key}]`, error)
}

if (props.entry.error || !props.entry.module_url) fail(props.entry.error || __('This plugin has not been built yet.'))

function navigate(to) {
  return router.push(appLocation(props.entry.app, to))
}

provide(PLUGIN_CONTEXT, {
  plugin: { app: props.entry.app, place: props.entry.place, name: props.entry.name, label: props.entry.label },
  path: toRef(props, 'path'),
  query: toRef(props, 'query'),
  record: toRef(props, 'record'),
  reload: () => emit('reload'),
  navigate,
  openSettings: (tab) => openPluginSettings(props.entry.app, tab),
  toast,
  __,
})

const Plugin = shallowRef(null)

async function load() {
  try {
    const { app, place, name, module_url } = props.entry
    const url = import.meta.env.DEV ? `/@commera-plugin/${app}/${place}/${name}` : module_url
    Plugin.value = (await import(/* @vite-ignore */ url)).default
  } catch (error) {
    fail(error)
  }
}

if (!failure.value) load()

// A failed import, a render error or a throwing handler all land here; returning false keeps the rest of the dashboard alive.
onErrorCaptured((error) => {
  fail(error)
  return false
})
</script>

<template>
  <EmptyState
    v-if="failure"
    :compact="compact"
    icon="lucide-triangle-alert"
    :title="failedTitle"
    :description="failure"
  />
  <component :is="Plugin" v-else-if="Plugin" @vue:mounted="emit('ready')" />
</template>
