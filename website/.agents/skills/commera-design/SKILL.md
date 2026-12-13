---
name: commera-design
description: Design, implement, or review public pages on Commera’s Astro website. Use for landing pages, release notes, responsive layouts, copy, icons, illustrations, screenshots, motion, and social cards that should match commera.app. For merchant dashboard UI, use the app’s own design conventions.
---

# Commera website design

Read [DESIGN.md](../../../DESIGN.md) first. Resolve the paths below from the repository root. Compare the relevant page with the homepage and release notes before editing.

## Choose a starting point

1. Write down who the page helps, the task they can complete, and what they should do next. Verify claims against the product or the supplied release material. Preserve requested wording.
2. Pick the closest existing composition.
   - For a product story, start at `src/pages/index.astro`. Pair a short promise with an illustration like `src/components/Hero.astro`, then demonstrate the task with a real screen.
   - For a reading page, follow the narrower introduction and separated rows in `src/pages/releases/[...view].astro` and `src/styles/releases.css`. Keep the main text easy to scan on a phone.
   - For an individual release, add Markdown in `src/content/releases/`. Follow [the release format](../../../README.md#release-notes) and `src/content.config.ts`. Check the date, version, tag, primary feature, and two or three smaller changes. Let the existing templates render all three views.
3. Check `src/layouts/Layout.astro`, `src/data/landing.ts`, and the corresponding components before adding styles, assets, links, or scripts. Reuse an existing block only when its behavior also fits.

## Build a page

For a new top-level route in `src/pages/`, this is a working starting point for a short introduction. Replace the example content with the page’s actual task.

```astro
---
import Layout from '../layouts/Layout.astro';
import Icon from '../components/Icon.astro';
import { LINKS } from '../data/landing';
---

<Layout title="Order fulfilment | Commera" description="Pack, label, and track each shipment from the order page.">
	<section class="wrap section fulfilment-intro">
		<h1>Order fulfilment</h1>
		<p>Ship the items that are ready now and track each package separately.</p>
		<div class="cta">
			<a class="button secondary" href={LINKS.docs}>
				Read the docs <Icon id="arrow-up-right" size={16} />
			</a>
		</div>
	</section>
</Layout>

<style>
	.fulfilment-intro h1 {
		margin: 0 0 18px;
		font-size: clamp(38px, 5.6vw, 78px);
	}
	.fulfilment-intro p {
		max-width: 46ch;
	}
	.fulfilment-intro .cta {
		justify-content: flex-start;
	}
</style>
```

- `Layout` supplies the header, mobile menu, `main`, closing call to action, and footer. Place content directly in its slot. Use scoped styles and distinctive class names. Global selectors already style `header`, `.hero`, `.mobile`, `h1 span`, and `h1 svg`.
- Use `LINKS` for shared destinations. Use root-relative links like `/#pricing` across pages. Changing `NAV_LINKS` affects multiple menus, so check them all.
- Keep primary content and links in Astro’s static HTML. Add a small script only for an interaction that needs one. Check component dependencies before copying markup. For example, the homepage screenshot tour needs `Dialogs.astro` and `src/scripts/landing.js`. A standalone image can use a plain responsive `img`.
- Give a new canonical page a unique title, description, and entry in `public/sitemap.xml`. For alternate views, set `canonicalPath` to the primary route, including the trailing slash. The layout marks other paths as `noindex`. Pass `socialImage` as an object with a root-relative PNG `src` and descriptive `alt` for a custom preview.

## Review the result

- Run `npm run build`. Inspect the generated page with `npm run preview` or the available local test setup. Compare it with the closest reference at the same width.
- Check 320px, 414 × 896, 768px, and 1440px. Resize across the page’s layout change and 1010/1011px for navigation. Fix clipped labels, crowded artwork, page-wide horizontal scroll, and unreadable screenshots at the source.
- Tab through the page, activate controls, dismiss dialogs with Escape, and confirm focus returns. Check reduced motion and read the page with JavaScript disabled.
- Verify links, loaded images, and the canonical, robots, and social tags in built HTML. For release work, inspect Timeline, Spotlight, and Archive. Open the changed entry and its media in each.
- Report what changed, which checks ran, and any unverified details. For review requests, identify the affected route, viewport, and source of each issue.
