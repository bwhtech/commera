export function emptyEntryForm(entry = {}) {
  return {
    label: entry.label ?? '',
    link_type: entry.link_type ?? '',
    item_groups: [...(entry.item_groups ?? [])],
    brand: entry.brand ?? '',
    url: entry.url ?? '',
    collection: entry.collection ?? '',
    product: entry.product ?? '',
    page: entry.page ?? '',
  }
}

const TARGET_FIELDS = {
  'Item Group': 'item_groups',
  Brand: 'brand',
  URL: 'url',
  Collection: 'collection',
  Product: 'product',
  Page: 'page',
}

export function linkTarget(form) {
  const field = TARGET_FIELDS[form.link_type]
  return field ? form[field] : null
}
