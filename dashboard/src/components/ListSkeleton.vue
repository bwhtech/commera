<script setup>
import { computed } from 'vue'
import { Skeleton } from 'frappe-ui'
import { ListCell, ListRow } from 'frappe-ui/list'

const props = defineProps({
  // Cells per row — match the parent List's column count so the placeholder
  // bars line up under the real headers.
  columns: { type: Number, required: true },
  rows: { type: Number, default: 5 },
  thumb: { type: String, default: '' },
  lines: { type: Number, default: 1 },
  rowClass: { type: String, default: '' },
})

// A row of identical bars reads as a progress bar, not as content. Cycling the
// widths gives the block the ragged edge real data has.
const widths = ['w-24', 'w-40', 'w-16', 'w-28', 'w-20', 'w-32']

const stacked = computed(() => Boolean(props.thumb || props.lines > 1))
</script>

<template>
  <!-- These rows carry no `value`, so a list in selection mode draws them without
       a checkbox. Harmless — the checkbox is start-padding rather than its own grid
       track, so the columns still line up — but it is why a refetch mid-selection
       looks a row narrower.
       The parent List and its headers stay mounted above this, and above an empty
       state too: showing the columns while there is nothing to put in them is the
       approved look here, not an oversight. -->
  <ListRow v-for="row in rows" :key="row" aria-hidden="true" :class="rowClass">
    <ListCell v-for="column in columns" :key="column">
      <div v-if="stacked && column === 1" class="flex min-w-0 flex-1 items-center gap-2.5">
        <Skeleton v-if="thumb" class="shrink-0 rounded-4" :class="thumb" />
        <div class="min-w-0 flex-1 space-y-1.5">
          <Skeleton
            v-for="line in lines"
            :key="line"
            class="max-w-full rounded-4"
            :class="[line === 1 ? 'h-3.5' : 'h-3', widths[(row + line) % widths.length]]"
          />
        </div>
      </div>
      <Skeleton v-else class="h-3.5 max-w-full rounded-4" :class="widths[(row + column) % widths.length]" />
    </ListCell>
  </ListRow>
</template>
