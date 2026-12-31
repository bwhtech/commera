import { toast } from 'frappe-ui'
import { askConfirm, askValue } from '../utils/confirmDialog'
import { DEFAULT_LOW_STOCK_LEVEL } from '../data/format'
import { productOptions } from '../data/product'
import { __ } from '../data/translation'

// Secondary product actions for More actions; server writes live in data/productActions.js and arrive via handlers.

// Prefer a published option's storefront route; fall back to any routed option so drafts still preview.
export function storefrontUrl(product) {
  const routed = product.variants.filter((variant) => variant.storefront_url)
  const path = (routed.find((variant) => variant.is_published) ?? routed[0])?.storefront_url
  return path ? new URL(path, window.location.origin).href : null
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
    confirmLabel: __('Save level'),
    returnFocus,
    submit: async (value) => {
      // Truncate to match server cint(level); the server reads 0 as "use the store default".
      const newLevel = Math.max(0, Math.trunc(Number(value) || 0))
      if (!(await save(newLevel))) return false

      toast.success(
        newLevel
          ? __('Low stock set to {0} or below', [newLevel])
          : __('Low stock reset to store default ({0} or below)', [DEFAULT_LOW_STOCK_LEVEL]),
      )
      onSaved?.()
      return true
    },
  })
}

export function buildProductActions(product, router, handlers = {}) {
  const isArchived = product.status === 'archived'
  const isLive = product.variants.some((variant) => variant.is_published)
  const liveUrl = storefrontUrl(product)
  const { options, sizes } = productOptions(product)
  const isSingleItem =
    !options.length && !sizes.length && product.variants.length === 1 && product.variants[0].sizes.length === 1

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
    product.tracks_stock !== false && {
      id: 'inventory',
      label: __('Stock'),
      items: [
        {
          key: 'restock',
          label: __('Set low-stock level'),
          icon: 'lucide-bell',
          onClick: () =>
            askLowStockLevel({
              message: isSingleItem
                ? __(
                    'This product is marked Low stock on the Stock screen at or below this number. Enter 0 to use the store default ({0}). Nobody is notified.',
                    [DEFAULT_LOW_STOCK_LEVEL],
                  )
                : __(
                    'Every variant of this product is marked Low stock on the Stock screen at or below this number. Enter 0 to use the store default ({0}). Nobody is notified.',
                    [DEFAULT_LOW_STOCK_LEVEL],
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
              title: __('Archive "{0}"?', [product.title]),
              message: __(
                'Unpublishes this product and hides it from your storefront. Past orders keep their line items, and you can restore it later.',
              ),
              confirmLabel: __('Archive product'),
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
              title: __('Delete "{0}"?', [product.title]),
              message: __(
                'Permanently deletes this product, its options, and all variants. Products with orders, stock history, quotes, or storefront views cannot be deleted — archive them instead.',
              ),
              confirmLabel: __('Delete product'),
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
    .filter(Boolean)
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
