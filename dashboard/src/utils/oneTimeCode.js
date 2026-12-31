export const CODE_LENGTH = 6

// Arabic and Persian keyboards type their own digits, which the server does not read.
const ARABIC_ZEROS = ['٠', '۰'].map((zero) => zero.codePointAt(0))

function toLatinDigit(character) {
  const point = character.codePointAt(0)
  const zero = ARABIC_ZEROS.find((start) => point >= start && point <= start + 9)
  return zero === undefined ? character : String(point - zero)
}

const toLatin = (text) => text.replace(/[٠-٩۰-۹]/g, toLatinDigit)

export const toDigits = (text) => toLatin(text).replace(/\D/g, '').slice(0, CODE_LENGTH)

// The one six-digit number in a text, also as "482 193": null when there is none, or more than one.
export function findCode(text) {
  const codes = [...toLatin(text).matchAll(/(?<!\d)(\d{3})[\s-]?(\d{3})(?!\d)/g)].map((match) => match[1] + match[2])
  return new Set(codes).size === 1 ? codes[0] : null
}

export const isPartOfCode = (text) => /^\s*\d{1,5}\s*$/.test(toLatin(text))
