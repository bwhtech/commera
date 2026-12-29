# Commera website

Marketing website for [Commera](https://commera.app/), the open-source eCommerce platform with built-in inventory, accounting, helpdesk, themes, and AI agents.

Built with [Astro](https://astro.build/). Netlify deploys it from the `website/` folder of the Commera repo on every push to `develop` that changes this folder. `netlify.toml` holds the build, headers, redirects, and the Markdown edge function.

## Designing pages

Follow the [Commera design guide](DESIGN.md) for layout, colours, typography, artwork, and mobile behaviour. Agents can invoke [`$commera-design`](.agents/skills/commera-design/SKILL.md) to build or review a page.

## Development

Run these commands from `website/`.

```sh
npm install
npm run dev
```

### Editing feature page copy

Open `/features/order-fulfilment/?edit` or `/features/ai-agents/?edit` in development, or build a static review with `PUBLIC_COPY_EDITOR=true npm run build`. The standard production build excludes the editor.

Tap the outlined text to edit it. Collapsible answers expand while editing and return to normal accordions on **Preview**, which also hides editing controls and restores links. Drafts stay in this browser per route. Use **Copy changes** to share the edited fields in chat for application to the source files. If clipboard access is blocked, attach the downloaded text file instead.

## Production build

```sh
npm run build
npm run preview
```

### Social (OG) images

Open Graph PNGs (`1200 × 630`) for the homepage, changelog, and feature pages are generated automatically during `npm run build` (and live in `npm run dev`) by `src/pages/og/[...slug].png.ts`, using the shared layout in `src/lib/og/`. Keep the 2D illustrations in `src/assets/og/`. Register new cards in `src/data/features.ts` (for feature pages) or `src/data/og.ts` (for industries, comparisons, and regions) and point `socialImage.src` to `ogImagePath(route)`.

## Changelog

Add one Markdown file per release in `src/content/releases/`. Astro builds the full page at `/changelog/` from these files. The newest publication date gets the Latest label. Higher version numbers come first on the same day. No GitHub API calls are needed to build or read the page.

```md
---
version: v16.0.0-beta.9
date: "2026-12-10"
title: Build a storefront from a prompt
summary: Describe your store to Bob and get a first draft in Frappe Builder.
media:
  - type: image
    src: /assets/landing/shots/builder.webp
    width: 2000
    height: 1214
    alt: A coastal clothing store in Frappe Builder.
---

### Also in this release

- **Split shipments.** Ship one order in several parcels.
```

Use the GitHub release date in UTC and quote it as shown. The version is the page anchor and GitHub tag. If the tag differs, add `tag: v16-beta.1` as in the first beta. The body and media list are optional.

Put local media in `public/assets/releases/` and reference it as `/assets/releases/filename`. Images accept an optional responsive `srcset`. For video, add one of these entries to the media list and replace the example values. Use a 16:9 poster.

```yaml
  - type: video
    src: /assets/releases/demo.mp4
    title: A tour of the new dashboard
    poster: /assets/releases/demo.jpg
  - type: youtube
    id: "VIDEO_ID_11"
    title: Setting up a store
    poster: /assets/releases/setup.webp
```

The **Tweak** panel switches between Timeline, Spotlight, and Archive. It appears in development and on the two alternate routes. Open `/changelog/?tweak` to see it on the production build. Only the timeline is listed in the sitemap and indexed.
