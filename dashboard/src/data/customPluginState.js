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
      description: __('Build its pages in Studio and publish them. The plugin then goes live by itself.'),
    }
  }
  if (plugin.state === 'building') {
    return {
      theme: 'blue',
      title: __('Getting the pages ready'),
      description: __('This usually takes less than a minute. The screen updates by itself.'),
    }
  }
  if (plugin.state !== 'build_failed') return null
  return {
    theme: 'red',
    title: __("This plugin can't open"),
    description: plugin.is_island
      ? __('Go to Studio and publish it again. If Studio shows an error, fix that first.')
      : __("Publish as Island is off in Studio. Turn it on in the app's settings, then publish the app again."),
  }
}

// The parts of one line, in order.
export function pluginSummary(plugin) {
  if (!plugin.pages.length) return [__('No published pages')]
  if (plugin.state !== 'live') return [publishedPageCount(plugin)]
  const pages = sidebarPageCount(plugin)
  return plugin.share_with_users ? [pages, __('Shared')] : [pages]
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
