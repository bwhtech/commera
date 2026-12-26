import { toast } from 'frappe-ui'
import { askConfirm, askValue } from '../utils/confirmDialog'
import { DEFAULT_LOW_STOCK_LEVEL } from '../data/format'
import { liveOrigin } from '../data/host'
import { __ } from '../data/translation'

// Secondary product actions for More actions; server writes live in data/productActions.js and arrive via handlers.

// Prefer a published option's storefront route; fall back to any routed option so drafts still preview.
export function storefrontUrl(product) {
  const routed = product.variants.filter((variant) => variant.storefront_url)
  const path = (routed.find((variant) => variant.is_published) ?? routed[0])?.storefront_url
  return path ? new URL(path, liveOrigin() || window.location.origin).href : null
}

// Clipboard access can fail over plain HTTP or embedded browsers; surface the URL for manual copy.
export async function copyProductLink(url) {
  try {
    await navigator.clipboard.writeText(url)
    toast.success(__('Link copied'))
  } catch {
    toast.error(__('Could not copy the link'), { description: url })
  }
}

// `level` is null when the sizes differ; `save(level)` resolves falsy on a refusal, which keeps the dialog open.
export function askLowStockLevel({ message, level, save, onSaved, returnFocus }) {
  askValue({
    title: __('Set low-stock level'),
    message,
    label: __('Low-stock level'),
    type: 'number',
    value: String(level ?? ''),
    confirmLabel: __('Save'),
    returnFocus,
    submit: async (value) => {
      // Truncate to match server cint(level); the server reads 0 as "use the store default".
      const newLevel = Math.max(0, Math.trunc(Number(value) || 0))
      if (!(await save(newLevel))) return false

      toast.success(__('Low stock now reads at {0} or below', [newLevel || DEFAULT_LOW_STOCK_LEVEL]))
      onSaved?.()
      return true
    },
  })
}

export function buildProductActions(product, router, handlers = {}) {
  const isArchived = product.status === 'archived'
  const isLive = product.variants.some((variant) => variant.is_published)
  const liveUrl = storefrontUrl(product)

  const groups = [
    {
      id: 'storefront',
      label: __('Store'),
      items: [
        liveUrl && {
          key: 'preview',
          label: isLive ? __('View on store') : __('Preview on store'),
          icon: 'lucide-external-link',
          onClick: () => window.open(liveUrl, '_blank', 'noopener'),
        },
        liveUrl && {
          key: 'link',
          label: __('Copy link'),
          icon: 'lucide-link',
          onClick: () => copyProductLink(liveUrl),
        },
      ],
    },
    {
      id: 'inventory',
      label: __('Stock'),
      items: [
        {
          key: 'restock',
          label: __('Set low-stock level'),
          icon: 'lucide-bell',
          onClick: () =>
            askLowStockLevel({
              message: __(
                'Every size of this product reads as Low stock on the Stock screen at or below this number. Nobody is notified.',
              ),
              level: product.restock_level,
              save: (level) => handlers.onSetRestockLevel?.(level),
              onSaved: () => handlers.onReload?.(),
              returnFocus: handlers.returnFocus,
            }),
        },
      ],
    },
    {
      id: 'manage',
      label: __('Manage'),
      items: [
        {
          key: 'archive',
          label: isArchived ? __('Restore from archive') : __('Archive'),
          icon: isArchived ? 'lucide-archive-restore' : 'lucide-archive',
          // Restoring is undoable; archiving removes the product from the storefront so it confirms first.
          onClick: async () => {
            if (isArchived) {
              handlers.onToggleArchive()
              return
            }
            const confirmed = await askConfirm({
              title: __('Archive this product?'),
              message: __('It leaves the storefront. Past orders keep their line items.'),
              confirmLabel: __('Archive'),
              cancelLabel: __('Cancel'),
              returnFocus: handlers.returnFocus,
            })
            if (confirmed) handlers.onToggleArchive()
          },
        },
        {
          key: 'delete',
          label: __('Delete'),
          icon: 'lucide-trash-2',
          theme: 'red',
          onClick: async () => {
            const confirmed = await askConfirm({
              title: __('Delete {0}?', [product.title]),
              message: __(
                'This removes the product, its options and every size under it, for good. A product that has ever been ordered cannot be deleted. Archive it instead, and its past orders keep their line items.',
              ),
              confirmLabel: __('Delete'),
              cancelLabel: __('Cancel'),
              returnFocus: handlers.returnFocus,
            })
            if (!confirmed) return
            const deleted = await handlers.onDelete?.()
            if (!deleted) return
            toast.success(__('{0} deleted', [product.title]))
            router.push('/products')
          },
        },
      ],
    },
  ]
    .map((group) => ({ ...group, items: group.items.filter(Boolean) }))
    .filter((group) => group.items.length)

  return { groups }
}

export function asDropdownOptions(groups) {
  return groups.map((group) => ({
    group: group.label,
    options: group.items.map(({ label, icon, onClick, theme }) => ({ label, icon, onClick, theme })),
  }))
}
