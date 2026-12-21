/**
 * Maps the translated labels a Filter Select shows back to the keys the server reads.
 * `keysFor` is { fieldname: { label: key } }; other fields and unknown labels pass through.
 */
export function labelsToKeys(wire, keysFor = {}) {
  return wire.map(([fieldname, operator, value]) => {
    const keyFor = keysFor[fieldname]
    if (!keyFor || operator === 'is') return [fieldname, operator, value]
    const toKey = (label) => keyFor[label] ?? label
    return [fieldname, operator, Array.isArray(value) ? value.map(toKey) : toKey(value)]
  })
}

/** { label: value } for the collection options useCollections() loads. */
export function collectionKeys(options = []) {
  return Object.fromEntries(options.map((option) => [option.label, option.value]))
}
