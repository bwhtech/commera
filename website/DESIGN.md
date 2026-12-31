# Designing for Commera

Commera helps merchants run a store. Give each page one clear job. Start with the merchant’s words, show a real outcome, and place the next useful action close to the explanation.

Use this guide with the [Commera design skill](.agents/skills/commera-design/SKILL.md). The [homepage](https://commera.app/) and [changelog](https://commera.app/changelog/) show two ways to use the same visual language.

## Choose a composition

| | Product story | Release or reading page |
| --- | --- | --- |
| First screen | Short promise, one paragraph, primary action and optional demo. Give the illustration the right 47% of the grid. | Compact introduction with a useful text link. Reserve about 35% for a small illustration so the first entry arrives quickly. |
| Content | Show the product in use. Follow a screenshot with the specific benefit it demonstrates. Group related choices like themes or integrations. | Put the date and version in a 220px sticky column. Give the headline, summary, media, and details the remaining width. Divide entries with a fine rule. |
| On a phone | Center the introduction, keep actions together when they fit, then show the artwork. | Keep the text left aligned. Put metadata above the heading and keep media next to the relevant paragraph. |
| Reference | [Hero](src/components/Hero.astro) and [Platform](src/components/Platform.astro) | [Release entry](src/components/releases/Release.astro) and [timeline styles](src/styles/releases.css) |

Write in sentence case by default. Keep approved titles intact. For a heading like “Revamped Order Fulfilment”, explain what changed straight away. “You can now ship one order in multiple packages and track each delivery separately.” Use the same names merchants see in the app. Label actions with a verb and an object, such as “Start your store” or “View demo store”.

## Colour and surfaces

[Layout](src/layouts/Layout.astro) loads [base.css](src/styles/base.css) followed by [landing.css](src/styles/landing.css). These are the resulting light values. The dark pairs follow in [Light and dark appearance](#light-and-dark-appearance). Use the existing variables and classes so changes carry through.

| Role | Token or class | Appearance |
| --- | --- | --- |
| Canvas and sections | `--paper`, `--wash` | White `#fff` with occasional warm `#faf9f7` bands around related content |
| Headings and copy | `--ink`, `--quiet` | `#191918` for strong text, `#595858` for explanations and metadata |
| Dividers | `--border` | 1px `#e8e6e3` between entries or sections |
| Emphasis | `--accent` | `#ff721c` for small marks and the current navigation underline |
| Primary action | `.button.primary` | `#ff781f` with dark `#281301` text and a subtle inset highlight |
| Supporting actions | `.button.secondary`, `.header-cta` | White with an inset outline for the secondary action, ink with white text in the header |
| Status | `.new-label`, `.benefits .icon` | “Latest” in `#9e3e05` on `#fff0e4`, benefit checks in `#258257` |
| Keyboard focus | `:focus-visible` | 3px `#4084ed` outline with a 4px offset |

Keep long stretches of the page on plain `--paper`. Use spacing and rules to separate ideas. Reserve shadows for objects that sit above the page, such as screenshot frames, floating order details, and dialogs. Use `--radius` (11px) for buttons, 16–18px for large media, and pills for short labels. Keep small text dark on orange. Pair status colour with words or a recognisable symbol.

### Light and dark appearance

The page follows the system scheme. The Appearance control in the header and in the mobile menu adds explicit Light and Dark choices. Layout.astro saves the choice and sets `data-theme="light"` or `"dark"` on `<html>`. With no attribute, which includes pages without JavaScript, the page follows the system. Without JavaScript the control stays hidden.

- Write every themed colour as `light-dark(light, dark)`, preferably in a token. Lightning CSS (`astro.config.mjs`) compiles each pair into custom properties driven by `color-scheme`, in dev and in the build, so browsers without `light-dark()` get both themes too. Do not add `@supports` gates or light-only fallback declarations.
- A compiled pair resolves on the element that declares it, not where a child uses it. If a subtree sets its own `color-scheme`, redeclare the tokens it uses there. For example, `.fd-panel` and `.fd-tabs` in [Agents](src/components/Agents.astro) stay light over the real light Flow recording.
- Keep light values as listed above. The main dark pairs are `--paper` `#161513`, `--wash` `#1e1d1b`, `--surface` `#282724` for raised controls and dialogs, `--border` `#3b3935`, `--ink` `#f6f4f0`, `--quiet` `#bcb8b2`, `--focus` `#7aa9f7`, and `--positive` `#5cc994`. `--accent` and the primary button stay orange in both themes. Shadows get darker and stronger on charcoal. Use `--shadow-pill`, `--shadow-float`, and `--shadow-lift`, or a `light-dark()` shadow colour.
- Some rules cannot use a colour pair, such as an image `mask` or `filter`. Write them twice: once for `:root[data-theme="dark"]` and once for `:root:not([data-theme])` inside `@media (prefers-color-scheme: dark)`. Examples are the partner logo inversion and the ChatGPT mark.
- Product screenshots and recordings show the real light app. Do not invert or tint them. Frame them with `--border` and a `light-dark()` shadow, as in Ecosystem and `#storefront`.
- The [miniature shop](artwork/shop.blend) and [Changelog parcel](artwork/parcel.blend) include soft shadows on transparent backgrounds. Preserve their alpha channels for both themes.
- Check each change in System, Light, and Dark, with the system set to light and to dark, and once with JavaScript disabled.

## Typography and spacing

Both `--display` and `--body` use the local variable DM Sans. Inherit the global styles first. Balance headings, keep the opening paragraph around 480px wide, and allow text to wrap naturally.

| Use | Size and line height | Weight and tracking |
| --- | --- | --- |
| Homepage title | `min(5.83vw, 81px)` / 1.035 on wide screens | 670, −0.071em |
| Reading page title | `clamp(52px, 5.6vw, 78px)`, then `clamp(38px, 9.8vw, 60px)` at 800px and below | Same as homepage title |
| Section heading | `clamp(36px, 3.8vw, 56px)` / 1.08 | 650, −0.055em |
| Release heading | 30–40px / 1.12, then 26–34px on narrow screens | 650, −0.05em |
| Paragraph | 18/28px, then 17/26px on phones | Regular, −0.015em |
| Release details | 17/27px, then 16/25px on phones | Regular, with bold feature names |

- Center content with `.wrap` at `min(1200px, 86%)`. Cap reading pages at 1040px. For a full-width tinted band, put `.wrap` inside the section.
- Use `.section` for 76–114px of vertical padding, reduced to 62px on phones. Repeated release entries use 38–62px, then 32px at 800px and below.
- Start with 6–8px between an icon and label, 12–18px between related lines of copy, 24px between copy and media, and 32px or more between groups.
- Use `.cta` for wrapping actions with a 14px gap, reduced to 10px on phones. Standard buttons are at least 54px tall on desktop and 48px on phones.
- For emphasis, reuse the orange brush path from [Hero](src/components/Hero.astro) under one short word. The shared `h1 span` cannot wrap. Keep longer phrases outside it and isolate the heading’s stacking context so the brush stays visible.

## Icons and illustrations

Use [Icon.astro](src/components/Icon.astro) with a name from the [SVG sprite](public/assets/landing/icons.svg). For example, `<Icon id="arrow-up-right" size={18} />` follows a link to another site. Use `arrow-right` for forward navigation, `tag` for versions, `package` for orders, and `expand` for a larger view.

Use 15–18px inline and 20–24px for standalone controls. Match the Lucide symbols with a 24 × 24 viewBox, no fill, 1.8px current-colour strokes, and round caps and joins. The component hides its SVG from assistive technology. Give icon-only buttons an accessible name. Use the [Commera mark](public/assets/commera.svg) and [partner assets](public/assets/landing/integrations/) for identities.

<p>
  <img src="public/assets/landing/shop-600.webp" height="172" alt="The homepage miniature shop with an orange awning">
  <img src="public/assets/releases/parcel.webp" height="172" alt="The changelog megaphone emerging from an open parcel">
</p>

Choose one physical object that explains the page at a glance. The shop introduces selling. The megaphone in a parcel announces product updates. For a shipping page, try a partly packed carton with a roll of orange tape.

- Art direct a miniature in three-quarter view with rounded edges, tactile paper or painted surfaces, warm ivory, kraft brown, and a single tangerine accent. Use soft studio light, a faint contact shadow, and generous white space. Keep lettering and interface text in HTML.
- For the dotted halo, follow `.shop::before` or `.release-art::before`. Space warm 1px dots 18–19px apart and fade them at both edges with a radial mask. Keep the texture behind the object and away from copy.
- Anchor any floating UI to the illustration container. Scale it with the art and check that it leaves the subject visible. Remove a decorative overlay if it obscures the product on mobile.
- For a [social card](#rendering-the-social-cards), use a 1200 × 630 PNG with the Commera mark, a short dark headline on the left, and the page’s object on the right. Check readability at thumbnail size.

### Rendering the homepage shop

Open [shop.blend](artwork/shop.blend) in Blender 4.5. Render three transparent 1728px square frames with the saved camera. Change Camera under Ray Visibility on the meshes so they still cast shadows.

1. Hide the **Top parcel** meshes from the camera and render the lit shop. For the unlit frame, set the point lights and bulb emission to zero and the bulb base colour to linear RGB (0.51, 0.49, 0.43). Export the unlit shop as AVIF at the widths in [SHOP_IMAGE](src/data/landing.ts) and as WebP at 600, 800 and 1152px under `public/assets/landing/`.
2. Resize both frames to 1000px and crop each to 680 × 360px at (180, 340). Subtract the unlit RGB values from the lit ones, subtract one level for noise and clamp at zero. Export the result as `shop-lights.webp`. The CSS adds this light back after a brief flicker. With reduced motion or scripts disabled, the shop starts lit.
3. Restore the lights and show only the **Top parcel** meshes to the camera. Crop a 233 × 190px rectangle from the top left offset (1080, 1184) and resize it to 172 × 140px for `shop-parcel.webp`. If you change the framing, update both layer positions in CSS and check the parcel pivot against the box underneath.

### Rendering the Changelog illustration

Render [parcel.blend](artwork/parcel.blend) at 1600 × 1600px. Separate the **Celebration** objects from the carton and megaphone. Pad the base by 400px on each side and resize it to 816 × 544px for [parcel.webp](public/assets/releases/parcel.webp).

For [parcel-accents.webp](public/assets/releases/parcel-accents.webp), crop four 300 × 448px cells from the original square frame. Centre them on the sound marks (1376, 320), right star (1358, 672), top star (584, 224) and left star (356, 384). Keep only the named objects in each cell. Join the cells horizontally in that order and resize the strip to 600 × 224px. The positions in [releases.css](src/styles/releases.css) match the padded base.

### Rendering the fulfilment illustration

Open [fulfilment.blend](artwork/fulfilment.blend) in Blender 4.5. Render the saved camera at 1600 × 1280 with Cycles and film transparency. Keep the shadow plane visible. Astro fingerprints the imported artwork so browsers pick up each new render. The page adds the dotted halo.

For the [animated truck](src/components/FulfilmentTruck.astro), keep the same framing on each transparent layer. Export `chassis`, `body` and `parcels` at 640 and 1280px wide in [motion](src/assets/fulfilment/motion/). The chassis carries the wheel wells, tyres, hubs, step and truck shadow. Leave off the visible lug bolts, which rotate in the browser. Use the chassis as a holdout for the body. Keep the parcels and their shadow together so they stay still.

### Rendering Flow Approval

The [AI agents scene](artwork/ai-agents.blend) uses the Idle and Done expressions from [Frappe Flow Moods](https://frappe.io/moods). Keep the gap at the upper left of the mark. Use the saved orthographic camera with Cycles, transparent film, and a 1280 × 1024 canvas.

Export the objects by their `pass` property. Keep the key seat with `Flow`. Render `Shadow` separately, soften it with an 8px Gaussian blur, and composite it under `Flow`. Hide both eye sets for the body pass. Render `Idle`, `Done`, `Key`, and `Stars` separately for the [hero](src/components/ai-agents/AiAgentsHeroArt.astro). Keep all five layers registered at 640 and 1280px wide in [motion](src/assets/ai-agents/motion/), with lowercase names and `glints` for `Stars`.

### Rendering the customisations illustration

Open [customisations.blend](artwork/customisations.blend) in Blender 4.5. Render the saved camera at 1280 × 1024 with Cycles and transparent film. Use Camera under Ray Visibility to isolate each `pass` value on the meshes and curves. Export `shop`, `pencil`, `ruler`, `spanner`, and `brush` as transparent WebP layers at 640 and 1280px wide under [motion](src/assets/customisations/motion/). Keep the full canvas so the tools pivot inside the tray. If the camera moves, update the awning clip and tool origins in [Toolbox](src/components/customisations/Toolbox.astro).

### Rendering the inventory illustration

Open [inventory-management.blend](artwork/inventory-management.blend) in Blender 4.5. Render the saved 5:4 orthographic camera at 1280 × 1024 with Cycles and film transparency.

For the [animated station](src/components/inventory/InventoryHeroArt.astro), export registered 640 and 1280px transparent layers under [motion](src/assets/inventory/motion/): `rack-back`, `bin-shadow`, `stock-bin`, `rack-front` (including the two lower-left cartons so they sit in front of the sliding bin, with both side hoops as holdouts), `counter-7` and `counter-8`, plus `scan-light` from the lit-minus-unlit scanner pass. Project the barcode quad, lower-shelf shadow clip, bin slide vector, and third digit slot at 1280 × 1024 resolution.

### Rendering the gift card

Open [gift-cards.blend](artwork/gift-cards.blend) in Blender 4.5. Keep the saved camera, Khronos PBR Neutral colour transform, and transparent 1280 × 1024 frame. Render the bare `card` in Cycles with the wrapping and shadow hidden. Render the `horizontal` and `vertical` bands separately, with the card as a holdout to hide the back of the ribbon. Export the shadow cast by the bow on the bare paper as `shade` so it appears as the loops open. Use Camera under Ray Visibility to isolate the remaining passes, `shadow`, `tails`, `left`, `right`, and `knot`.

Export the [layers](src/assets/gift-cards/motion/) at 640 and 1280px wide without cropping. If you move the camera, update the ribbon reveals and the knot and shadow pivots in [GiftCard](src/components/GiftCard.astro).

### Feature pages

The [shared layout](src/layouts/Feature.astro) uses the entries in [features.ts](src/data/features.ts). Add the route to [landing.ts](src/data/landing.ts) and include its examples in [the Markdown renderer](src/lib/markdown/features.ts). Keep the order of the examples consistent with the page.

### Rendering the social cards

The [OG endpoint](src/pages/og/[...slug].png.ts) renders 1200 × 630 PNGs at build time using the [shared layout](src/lib/og/layout.ts) and [card registry](src/data/og.ts). The homepage and changelog use larger headlines. Feature pages supply their subtitle, illustration filename, and image description in [features.ts](src/data/features.ts).

The Shopify comparison uses its own layout: two brand names over [shops.svg](src/assets/comparison/shops.svg). Change its slug in `og.ts` when the picture changes, so apps that saved the old preview fetch the new one.

Draw each [social illustration](src/assets/og/) on a transparent 500 × 460 SVG canvas. Use flat fills, dark brown outlines (`#452616`), rounded joins, and orange accents (`#ff771e`). Keep text and the brand lockup in the shared layout. The 3D illustrations and their animation layers belong to the pages themselves.

## Product media

Show the actual feature with realistic demo data. For example, the [fulfilment screen](public/assets/releases/packages-1200.webp) shows different delivery states inside one order. Capture a clean, settled screen with Clean UI Shot on a plain background. Exclude real customer details, browser chrome, distracting cursors, and unrelated notifications.

- Export responsive WebP files. For wide screens, use the existing 720, 1200, and 2000px widths when the source supports them. Supply intrinsic dimensions, accurate `sizes`, and `srcset`. Describe the useful state in alt text. Use empty alt text for purely decorative art.
- Capture phones at an iPhone XR viewport of **414 × 896 CSS pixels**. Save each screen separately at 414 × 896 and 828 × 1792. Follow [beta 8](src/content/releases/beta-8.md) to give each image its own link and zoom target.
- For multiple portrait images the release template creates a shared warm background, 4% gaps, 6% vertical and 5% horizontal padding, and rounded screens. At 540px and below, the gallery scrolls horizontally with 18px gaps and snaps one screen into view. Keep the page itself within the viewport.
- Prioritise only the likely largest image above the fold. Lazy-load lower images with asynchronous decoding. Use a poster and `preload="none"` for video. Load a YouTube player on activation as in [Media](src/components/releases/Media.astro) and [Viewer](src/components/releases/Viewer.astro).

## Responsive behaviour and motion

| Width | What to check |
| --- | --- |
| 1080px and below | The wrapper becomes 90% wide. Keep enough room for the title and art without shrinking labels. |
| 1010px and below | The shared menu collapses. Test just above this boundary too, especially after adding a navigation link. |
| 830px and below | The homepage hero stacks with 60px between copy and artwork. |
| 800px and below | Release dates stop sticking. Keep the 28px timeline inset and 18px between groups. Check that the small illustration clears the headline. |
| 540px and below | The wrapper becomes 89% wide. The 42px hero gap leaves room for the revenue card above the awning. Check touch targets, wrapping buttons, and the next visible screen in a swipe gallery. |

Use `var(--ease-out)` for short transitions. Follow the existing 160ms press feedback, 180–220ms dialog transitions, and 420ms brush reveal. Keep hover effects inside `(hover: hover) and (pointer: fine)`. Make controls discoverable by touch and keyboard. Respect reduced motion and render the final readable state even when animations or scripts never run.
