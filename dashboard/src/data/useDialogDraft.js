import { useStorage } from '@vueuse/core'
import { bootValue } from './boot.js'

const DRAFT_VERSION = 1

const isRecord = (value) => Boolean(value) && typeof value === 'object' && !Array.isArray(value)

function isSameKind(empty, value) {
  if (empty === null) return value === null || typeof value === 'string' || typeof value === 'number'
  if (Array.isArray(empty)) return Array.isArray(value)
  if (isRecord(empty)) return isRecord(value)
  return typeof value === typeof empty
}

export function readDraft(raw, emptyDraft) {
  let stored = null
  try {
    stored = JSON.parse(raw)
  } catch {
    stored = null
  }
  const fields = stored?.version === DRAFT_VERSION && isRecord(stored.draft) ? stored.draft : {}
  return Object.fromEntries(
    Object.entries(emptyDraft).map(([field, empty]) => [field, isSameKind(empty, fields[field]) ? fields[field] : empty]),
  )
}

export function useDialogDraft(name, createEmptyDraft) {
  const stored = useStorage(`commera:draft:${bootValue('user', '')}:${name}`, createEmptyDraft(), undefined, {
    serializer: {
      read: (raw) => readDraft(raw, createEmptyDraft()),
      write: (draft) => JSON.stringify({ version: DRAFT_VERSION, draft }),
    },
    listenToStorageChanges: false,
  })
  const draft = stored.value

  function resetDraft() {
    Object.assign(draft, createEmptyDraft())
  }

  return { draft, resetDraft }
}
