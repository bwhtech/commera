import { h } from 'vue'

// frappe-ui accepts a component wherever it accepts an icon name.
export function moduleIcon(name) {
  return () => h('svg', { viewBox: '0 0 24 24', 'aria-hidden': 'true' }, [
    h('use', { href: `#icon-commera-${name}-soft` }),
  ])
}

export const FlowIcon = moduleIcon('flow')
export const ShippingIcon = moduleIcon('shipping')
