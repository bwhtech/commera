<script setup>
/** Shown when the first page's chunk would not load even after the stale-chunk reload: a reload is the only way on. */
import { Button } from 'frappe-ui'
import EmptyState from './EmptyState.vue'

function reload() {
  window.location.reload()
}
</script>

<template>
  <EmptyState
    icon="lucide-triangle-alert"
    :title="__('This page did not load')"
    :description="__('Check your connection, then reload.')"
  >
    <Button variant="solid" :label="__('Reload page')" @click="reload" />
  </EmptyState>
</template>
