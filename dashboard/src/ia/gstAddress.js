const GSTIN_PATTERN = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/
const CHARACTERS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'

export const normalizeGstin = (value) => String(value ?? '').replace(/\s+/g, '').toUpperCase()

export const emptyGstAddress = () => ({ address_line1: '', city: '', state: '', pincode: '' })

export function isGstin(value) {
  const gstin = normalizeGstin(value)
  if (!GSTIN_PATTERN.test(gstin)) return false
  let total = 0
  for (let index = 13, factor = 2; index >= 0; index -= 1, factor = 3 - factor) {
    const product = factor * CHARACTERS.indexOf(gstin[index])
    total += Math.floor(product / 36) + (product % 36)
  }
  return CHARACTERS[(36 - (total % 36)) % 36] === gstin[14]
}

export function isGstAddressComplete(address) {
  return Boolean(address.address_line1.trim() && address.city.trim() && address.state && /^[1-9]\d{5}$/.test(address.pincode.trim()))
}

export function hasAddressForGstin(addresses, gstin, currentAddress) {
  return addresses.some(
    (row) => row.state_code === gstin.slice(0, 2) && (!row.gstin || row.gstin === gstin || row.name === currentAddress),
  )
}

export function prefillGstAddress(address, prefilled, next) {
  for (const key of Object.keys(address)) {
    if (!address[key].trim() || address[key] === prefilled[key]) address[key] = next[key] ?? ''
  }
}
