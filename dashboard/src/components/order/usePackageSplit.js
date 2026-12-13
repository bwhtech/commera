import { computed, reactive, ref, watch } from 'vue'

/**
 * Shared inline split-selection state for To ship and Packing package cards.
 */
export function usePackageSplit(linesRef, canSplitRef, resetKeyRef, keyField = 'so_detail') {
  const splitting = ref(false)
  const selectable = computed(() => canSplitRef.value && splitting.value)
  const picks = reactive({})
  const keyOf = (line) => line?.[keyField] || line?.so_detail || ''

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

  const linesByKey = computed(() => {
    const map = {}
    for (const line of linesRef.value ?? []) {
      const key = keyOf(line)
      if (key) map[key] = line
    }
    return map
  })

  const pickList = computed(() =>
    Object.entries(picks).map(([key, qty]) => {
      const line = linesByKey.value[key]
      if (keyField === 'dn_detail' && line?.dn_detail) {
        return line.so_detail
          ? { dn_detail: line.dn_detail, so_detail: line.so_detail, qty }
          : { dn_detail: line.dn_detail, qty }
      }
      return { so_detail: line?.so_detail || key, qty }
    }),
  )
  const picked = computed(() => Math.round(pickList.value.reduce((sum, pick) => sum + pick.qty, 0) * 1e6) / 1e6)
  const allPicked = computed(() => {
    const lines = linesRef.value ?? []
    if (!lines.length || picked.value <= 0) return false
    return lines.every((line) => {
      const key = keyOf(line)
      const lineQty = Number(line.qty) || 0
      return lineQty <= 0 || (Boolean(key) && (picks[key] || 0) >= lineQty - 1e-9)
    })
  })
  const somePicked = computed(() => picked.value > 0 && !allPicked.value)

  function toggle(line) {
    const key = keyOf(line)
    if (!key) return
    if (picks[key]) delete picks[key]
    else picks[key] = line.qty
  }

  function step(line, change) {
    const key = keyOf(line)
    if (!key) return
    const qty = Math.min(line.qty, Math.round(((picks[key] || 0) + change) * 1e6) / 1e6)
    if (qty <= 0) delete picks[key]
    else picks[key] = qty
  }

  function toggleAll() {
    if (picked.value) clearPicks()
    else {
      for (const line of linesRef.value ?? []) {
        const key = keyOf(line)
        if (key) picks[key] = line.qty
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
