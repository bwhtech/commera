<script setup>
import { Dialog } from 'frappe-ui'
import AppearancePicker from './settings/AppearancePicker.vue'
import { __ } from '../data/translation'
import { appearancePickerOpen } from '../ia/appearancePicker'
</script>

<template>
  <Dialog v-model:open="appearancePickerOpen" :title="__('Appearance')" size="md">
    <p class="mb-3 text-base text-ink-gray-6">
      {{ __('Choose how the dashboard looks on this device.') }}
    </p>
    <AppearancePicker />
  </Dialog>
</template>
