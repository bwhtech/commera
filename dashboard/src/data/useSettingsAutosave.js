import { ref } from 'vue'
import { toast } from 'frappe-ui'
import { __ } from './translation'

// Frappe stores checks as 1/0 and numbers as numbers, while an input hands back a string or a
// boolean, so two values are the same when they would be stored the same.
export function normalize(value) {
  if (value === true) return '1'
  if (value === false) return '0'
  return String(value ?? '')
}

// Extra params identify the record while each commit writes only its changed field.
export function useSettingsAutosave(save, { params = {}, preserveEdits = false } = {}) {
  const values = ref({})
  const stored = ref({})
  const fieldErrors = ref({})
  const fieldStatus = ref({})
  const revisions = {}
  const pending = {}

  // useCall shares one response and aborts overlapping requests, so each commit waits its turn.
  // A failed request must not wedge later writes.
  let queue = Promise.resolve()

  function enqueue(write) {
    const result = queue.then(write)
    queue = result.catch(() => {})
    return result
  }

  // Merged, not replaced: a panel adopts the fields it owns — a group, a section — one answer at
  // a time, and adopting one must not forget the rest.
  function adopt(record) {
    const next = { ...values.value }
    for (const [field, value] of Object.entries(record ?? {})) {
      const unchanged = normalize(values.value[field]) === normalize(stored.value[field])
      if (!preserveEdits || (unchanged && !pending[field])) next[field] = value
    }
    stored.value = { ...stored.value, ...record }
    values.value = next
  }

  // What is being typed, before it is worth writing.
  function set(fieldname, value) {
    values.value[fieldname] = value
    revisions[fieldname] = (revisions[fieldname] ?? 0) + 1
    if (fieldname in fieldErrors.value) {
      const next = { ...fieldErrors.value }
      delete next[fieldname]
      fieldErrors.value = next
    }
  }

  function revert(fieldname) {
    set(fieldname, stored.value[fieldname])
    fieldStatus.value = { ...fieldStatus.value, [fieldname]: 'idle' }
  }

  // `afterSave` is for panels whose stored truth is wider than the save's answer — an analytics
  // secret that only stops reading as missing once the settings are re-read.
  async function commit(fieldname, value, label, afterSave, feedback) {
    if (!pending[fieldname] && normalize(value) === normalize(stored.value[fieldname])) return null

    set(fieldname, value)
    const revision = revisions[fieldname]
    pending[fieldname] = (pending[fieldname] ?? 0) + 1
    fieldStatus.value = { ...fieldStatus.value, [fieldname]: 'saving' }

    return enqueue(async () => {
      let saved
      try {
        saved = await save.submit({ ...params, [fieldname]: value })
      } catch (error) {
        pending[fieldname] -= 1
        if (revisions[fieldname] === revision) {
          fieldErrors.value = { ...fieldErrors.value, [fieldname]: error }
          fieldStatus.value = { ...fieldStatus.value, [fieldname]: 'error' }
        }
        if (feedback && revisions[fieldname] === revision) feedback(error || true)
        else if (!preserveEdits) {
          values.value[fieldname] = stored.value[fieldname]
        }
        return null
      }

      pending[fieldname] -= 1
      if (preserveEdits) {
        const next = { ...values.value }
        for (const [field, savedValue] of Object.entries(saved)) {
          const unchanged = normalize(values.value[field]) === normalize(stored.value[field])
          const completed = field === fieldname && revisions[field] === revision
          if (completed || (field !== fieldname && unchanged && !pending[field])) next[field] = savedValue
        }
        stored.value = { ...stored.value, ...saved }
        values.value = next
      }
      if (afterSave) await afterSave(saved)
      else if (!preserveEdits) adopt(saved)

      if (revisions[fieldname] === revision) {
        fieldStatus.value = { ...fieldStatus.value, [fieldname]: 'saved' }
      }
      if (!feedback) toast.success(__('{0} saved', [label]))
      else if (revisions[fieldname] === revision) feedback(null)
      return saved
    })
  }

  return { values, stored, fieldErrors, fieldStatus, adopt, set, revert, commit }
}
