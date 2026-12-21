<script setup>
import { computed } from 'vue'
import { FormControl, Select } from 'frappe-ui'
import { __ } from '../data/translation'

const props = defineProps({
  address: { type: Object, required: true },
  states: { type: Array, default: () => [] },
})

const stateOptions = computed(() => props.states.map((state) => ({ label: state, value: state })))
</script>

<template>
  <div class="grid gap-3 sm:grid-cols-2">
    <FormControl
      v-model="address.address_line1"
      type="textarea"
      :rows="2"
      class="sm:col-span-2"
      :label="__('Address')"
      :placeholder="__('Street address')"
      required
    />
    <FormControl v-model="address.city" :label="__('City')" :placeholder="__('City')" required />
    <Select
      v-model="address.state"
      :label="__('State')"
      :options="stateOptions"
      :placeholder="__('Choose state')"
      required
    />
    <FormControl
      v-model="address.pincode"
      :label="__('PIN code')"
      inputmode="numeric"
      maxlength="6"
      :placeholder="__('6-digit PIN')"
      required
    />
  </div>
</template>
