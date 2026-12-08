<script setup>
import { computed } from 'vue'
import { Button, Dropdown } from 'frappe-ui'
import { __ } from '../../data/translation'

/** Links to the product page's sections, so Variants and Activity are one tap from the top. */
const props = defineProps({
  // { id, label } for each section on the page, in page order.
  sections: { type: Array, required: true },
})

function jump(id) {
  document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
}

const menu = computed(() => props.sections.map(({ id, label }) => ({ label, onClick: () => jump(id) })))
</script>

<template>
  <nav :aria-label="__('Sections')">
    <!-- -ms-2 lines the first label up with the cards below: a ghost button carries its own px-2. -->
    <div class="-ms-2 flex flex-wrap items-center gap-x-1 max-sm:hidden">
      <Button
        v-for="section in sections"
        :key="section.id"
        variant="ghost"
        size="sm"
        :label="section.label"
        class="!text-ink-gray-6 hover:!text-ink-gray-8"
        @click="jump(section.id)"
      />
    </div>
    <div class="sm:hidden">
      <Dropdown :options="menu">
        <Button variant="subtle" size="sm" icon-right="lucide-chevron-down" :label="__('Jump to')" />
      </Dropdown>
    </div>
  </nav>
</template>
