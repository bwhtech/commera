import { __ } from './translation.js'

// A null `domain` leaves the domain card out: off Frappe Cloud there is no domain panel to send the owner to.
export function buildHomeTasks(home, domain, siteHost) {
  const tasks = [
    {
      key: 'products',
      title: __('Add your products'),
      description: __('Your store has nothing to sell until you add a product and publish it.'),
      action: __('Add product'),
      required: true,
      done: home.tasks.products,
    },
    {
      key: 'payments',
      title: home.cod_enabled ? __('Take online payments') : __('Set up payments'),
      description: home.cod_enabled ? __('Cash on delivery is on. Add an online method if you want to take prepaid orders.') : __('Connect payment gateways like Stripe or Razorpay, or configure COD.'),
      action: __('Set up payments'),
      route: '/settings/payments',
      required: !home.cod_enabled,
      done: home.tasks.payments,
    },
    {
      key: 'shipping',
      title: __('Set up shipping'),
      description: __('Add delivery options or a shipping rule so checkout can quote delivery.'),
      action: __('Set up shipping'),
      route: '/settings/shipping',
      done: home.tasks.shipping,
    },
    {
      key: 'brand',
      title: __('Make it look like your brand'),
      description: __('Add your logo, hero image, and colors to match your brand.'),
      action: __('Customize theme'),
      route: '/storefront/theme',
      done: home.tasks.brand,
    },
  ]
  if (domain) tasks.push(buildDomainTask(domain, siteHost))
  return tasks
}

function buildDomainTask(domain, siteHost) {
  if (domain.status === 'ready') {
    return {
      key: 'domain',
      title: __('Make your domain primary'),
      description: __('{0} is connected. Make it the primary domain so shoppers land on it.', [domain.name]),
      action: __('Open domains'),
      route: '/settings/domains',
      done: false,
    }
  }
  if (domain.status === 'pending') {
    return {
      key: 'domain',
      title: __('Finishing your domain'),
      description: __('{0} is added. It goes live once DNS and the certificate are ready.', [domain.name]),
      action: __('View status'),
      route: '/settings/domains',
      done: false,
    }
  }
  return {
    key: 'domain',
    title: __('Add custom domain'),
    description: __('Use your own address instead of {0}.', [siteHost]),
    action: __('Add custom domain'),
    route: '/settings/domains',
    done: domain.status === 'connected',
  }
}

// Frappe Cloud / Pilot sites carry internal hostnames (such as site.local) alongside the
// public domain; they are never custom domains a merchant added and will never get TLS.
const isInternalDomain = (host) => /(^|\.)(local|localhost|internal)$/i.test(host ?? '')

export function describeDomains(domains) {
  if (!domains) return null
  const custom = domains.domains.filter((domain) => !domain.is_default && !isInternalDomain(domain.domain))
  const connected = custom.find((domain) => domain.is_primary && domain.tls)
  if (connected) return { status: 'connected', name: connected.domain }
  const ready = custom.find((domain) => domain.tls)
  if (ready) return { status: 'ready', name: ready.domain }
  if (custom.length) return { status: 'pending', name: custom[0].domain }
  return { status: 'none', name: null }
}

export function describePublishWarning(blockers) {
  const keys = new Set(blockers.map((task) => task.key))
  const missingProducts = keys.has('products')
  const missingPayments = keys.has('payments')
  if (missingProducts && missingPayments) {
    return {
      title: __('Publish before you can sell?'),
      message: __('You have no published products and no payment method turned on yet. Visitors will see an empty storefront and cannot check out.'),
    }
  }
  if (missingProducts) {
    return {
      title: __('Publish an empty store?'),
      message: __('You have not published any products yet. Visitors can open your storefront, but there will be nothing to buy.'),
    }
  }
  if (missingPayments) {
    return {
      title: __('Publish without payments?'),
      message: __('You have not turned on a payment method yet. Visitors can browse your products, but checkout will not work.'),
    }
  }
  return null
}

export function storeSlug(storeName) {
  return (storeName ?? '').toLowerCase().replace(/[^a-z0-9]+/g, '') || 'yourstore'
}

export function describeStoreStatus(isLive, blockerCount) {
  if (isLive) {
    return {
      dot: null,
      label: null,
      headline: __('Your store is live'),
      subline: __('Anyone with your store link can browse products and place orders.'),
    }
  }
  if (blockerCount) {
    return {
      dot: 'bg-surface-amber-7',
      label: null,
      headline: __('Your store is taking shape'),
      subline: __('Finish the essentials, then publish when you are ready.'),
    }
  }
  return {
    dot: null,
    label: null,
    headline: __('Your store is ready'),
    subline: __('Publish your store so customers can browse and place orders.'),
  }
}
