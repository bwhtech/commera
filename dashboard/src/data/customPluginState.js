import { __ } from './translation.js'

const STATES = {
  live: { label: __('Live'), theme: 'green' },
  draft: { label: __('Draft'), theme: 'gray' },
  building: { label: __('Building'), theme: 'blue' },
  build_failed: { label: __('Build failed'), theme: 'red' },
  off: { label: __('Off'), theme: 'gray' },
}

export function stateBadge(plugin) {
  return STATES[plugin.state]
}

// What to do next about a plugin that is not live yet, or null when nothing is needed.
export function stateNotice(plugin) {
  if (plugin.state === 'draft') {
    return {
      theme: 'blue',
      title: __('Not published yet'),
      description: __('Build its pages in Studio, then publish them there. The plugin goes live when Studio finishes publishing.'),
    }
  }
  if (plugin.state === 'building') {
    return {
      theme: 'blue',
      title: __('Getting the pages ready'),
      description: __('Commera is building this app for the dashboard. It usually takes less than a minute, and this screen updates by itself.'),
    }
  }
  if (plugin.state !== 'build_failed') return null
  return {
    theme: 'red',
    title: __("This plugin can't open in the dashboard"),
    description: plugin.is_island
      ? __('Open it in Studio and publish it again. If Studio shows an error, fix it first.')
      : __('Publish as Island is off in Studio. Turn it on in the settings of the Studio app, then publish the app again.'),
  }
}

export function pluginSummary(plugin) {
  if (!plugin.pages.length) return __('No published pages')
  const pages = plugin.state === 'live' ? sidebarPageCount(plugin) : publishedPageCount(plugin)
  return plugin.share_with_users ? __('{0} · Shared with Commera Users', [pages]) : pages
}

function sidebarPageCount(plugin) {
  const count = plugin.pages.filter((page) => !plugin.hidden_pages.includes(page.name)).length
  return count === 1 ? __('1 page in the sidebar') : __('{0} pages in the sidebar', [count])
}

function publishedPageCount(plugin) {
  const count = plugin.pages.length
  return count === 1 ? __('1 published page') : __('{0} published pages', [count])
}

export function toggleHiddenPage(hiddenPages, name, isShown) {
  const others = hiddenPages.filter((page) => page !== name)
  return isShown ? others : [...others, name]
}
