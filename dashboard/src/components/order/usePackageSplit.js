import { computed, reactive, ref, watch } from 'vue'

/**
 * Shared inline split-selection state for To ship and Packing package cards.
 */
export function usePackageSplit(linesRef, totalUnitsRef, canSplitRef, resetKeyRef) {
  const splitting = ref(false)
  const selectable = computed(() => canSplitRef.value && splitting.value)
  const picks = reactive({})

  const clearPicks = () => {
    for (const key of Object.keys(picks)) delete picks[key]
  }
  const enterSplit = () => {
    clearPicks()
    splitting.value = true
  }
  const exitSplit = () => {
    clearPicks()
    splitting.value = false
  }

  watch(resetKeyRef, exitSplit)
  watch(canSplitRef, (ok) => {
    if (!ok) exitSplit()
  })

  const pickList = computed(() =>
    Object.entries(picks).map(([so_detail, qty]) => ({ so_detail, qty })),
  )
  const picked = computed(() => pickList.value.reduce((sum, pick) => sum + pick.qty, 0))
  const allPicked = computed(() => picked.value > 0 && picked.value === totalUnitsRef.value)
  const somePicked = computed(() => picked.value > 0 && !allPicked.value)

  function toggle(line) {
    if (!line.so_detail) return
    if (picks[line.so_detail]) delete picks[line.so_detail]
    else picks[line.so_detail] = line.qty
  }

  function step(line, change) {
    if (!line.so_detail) return
    const qty = Math.min(line.qty, (picks[line.so_detail] || 0) + change)
    if (qty <= 0) delete picks[line.so_detail]
    else picks[line.so_detail] = qty
  }

  function toggleAll() {
    if (picked.value) clearPicks()
    else {
      for (const line of linesRef.value ?? []) {
        if (line.so_detail) picks[line.so_detail] = line.qty
      }
    }
  }

  return {
    splitting,
    selectable,
    picks,
    pickList,
    picked,
    allPicked,
    somePicked,
    clearPicks,
    enterSplit,
    exitSplit,
    toggle,
    step,
    toggleAll,
  }
}
