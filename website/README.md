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

## Production build

```sh
npm run build
npm run preview
```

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

