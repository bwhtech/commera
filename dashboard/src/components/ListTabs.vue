<script setup>
import { TabButtons } from 'frappe-ui'
import { useIsMobile } from '../utils/useIsMobile'

defineProps({ options: { type: Array, required: true } })
const model = defineModel({ type: String, required: true })

const isMobile = useIsMobile()
</script>

<template>
  <!-- On phones and narrow widths, clipped tabs fade at the cut edge and snap cleanly on swipe.
       `flex-auto` beats fluid's equal `flex-1` widths, which cut longer labels short. -->
  <div
    v-scroll-fade
    class="scroll-fade max-w-full overflow-x-auto snap-x snap-proximity"
    :class="{ 'w-full': isMobile }"
  >
    <TabButtons
      v-model="model"
      size="sm"
      :options="options"
      :fluid="isMobile"
      :class="
        isMobile
          ? 'w-max min-w-full [&_[data-slot=tab-button]]:min-w-max [&_[data-slot=tab-button]]:flex-auto [&_[data-slot=tab-button]]:snap-start'
          : 'w-max [&_[data-slot=tab-button]]:snap-start'
      "
    />
  </div>
</template>
