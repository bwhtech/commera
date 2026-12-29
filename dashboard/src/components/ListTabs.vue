<script setup>
import { ref, watch } from 'vue'
import { TabButtons } from 'frappe-ui'
import { useIsMobile } from '../utils/useIsMobile'

const props = defineProps({ options: { type: Array, required: true } })
const model = defineModel({ type: String, required: true })

const isMobile = useIsMobile()

// A page opened on a tab past the cut edge would look as if no tab were chosen; counts that load later push it there again.
const strip = ref(null)
watch(
  [strip, model, () => props.options.map((option) => option.label).join()],
  () => strip.value?.querySelector('[aria-checked="true"]')?.scrollIntoView({ inline: 'nearest', block: 'nearest' }),
  { flush: 'post' },
)
</script>

<template>
  <!-- On phones and narrow widths, clipped tabs fade at the cut edge and snap cleanly on swipe.
       `flex-auto` beats fluid's equal `flex-1` widths, which cut longer labels short. -->
  <div
    ref="strip"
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
