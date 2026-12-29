// Everything without a tab. A parent row (Analytics) is a disclosure rather than a destination,
// so it becomes a heading over its children.
export function getPhoneMenuSections(sections, tabs) {
  const rows = (section) => ({
    id: section.id,
    label: section.label,
    items: section.items.filter((item) => !item.children && !tabs.includes(item)),
  })
  const parents = (section) =>
    section.items
      .filter((item) => item.children)
      .map((parent) => ({ id: parent.to, label: parent.label, items: parent.children }))

  const primary = sections.filter((section) => section.id === 'primary')
  const plugins = sections.filter((section) => section.id === 'plugins')
  const core = sections.filter((section) => !primary.includes(section) && !plugins.includes(section))

  return [
    ...primary.map(rows),
    ...core.flatMap((section) => [rows(section), ...parents(section)]),
    ...primary.flatMap(parents),
    ...plugins.flatMap((section) => [rows(section), ...parents(section)]),
  ].filter((section) => section.items.length)
}
