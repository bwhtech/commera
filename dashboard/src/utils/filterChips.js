import { __ } from '../data/translation.js'

const OPERATOR_WORDS = {
  equals: () => __('is'),
  'not equals': () => __('is not'),
  like: () => __('contains'),
  'not like': () => __('does not contain'),
  in: () => __('is any of'),
  'not in': () => __('is none of'),
  '<': () => __('under'),
  '>': () => __('over'),
  '<=': () => __('at most'),
  '>=': () => __('at least'),
}

const DATE_WORDS = {
  '<': () => __('before'),
  '>': () => __('after'),
  '<=': () => __('on or before'),
  '>=': () => __('on or after'),
  equals: () => __('on'),
}

const isDate = (value) => /^\d{4}-\d{2}-\d{2}/.test(value)

/**
 * One applied Filter condition in words, such as "Total at least 5000" or "City is not set".
 * `formatDate` shows a date value; the page passes its own short date.
 */
export function describeCondition(condition, fields, formatDate = (value) => value) {
  const showValue = (value) => (isDate(value) ? formatDate(value) : String(value).replaceAll('%', ''))
  const label = fields.find((field) => field.fieldname === condition.fieldname)?.label ?? condition.fieldname
  const { operator, value } = condition
  if (operator === 'is') return value === 'set' ? __('{0} is set', [label]) : __('{0} is not set', [label])
  if (operator === 'between' && Array.isArray(value)) {
    return __('{0} between {1} and {2}', [label, showValue(value[0]), showValue(value[1])])
  }
  const shown = Array.isArray(value) ? value.map(showValue).join(', ') : showValue(value)
  const words = (isDate(value) && DATE_WORDS[operator]) || OPERATOR_WORDS[operator]
  return `${label} ${words ? words() : operator} ${shown}`
}

/** Conditions that carry a value; a row still being filled in is not a filter yet. */
export function appliedConditions(conditions) {
  return conditions
    .map((condition, index) => ({ condition, index }))
    .filter(({ condition }) => {
      const { value } = condition
      return Array.isArray(value) ? value.length > 0 : value !== '' && value !== null && value !== undefined
    })
}
