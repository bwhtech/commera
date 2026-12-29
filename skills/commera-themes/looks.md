# Looks

Six starting points. Take the closest one, then change its color, fonts, and home page so that it fits the store. Do not use a look as it is.

## How the file works

`tailwind.input.css` starts with the font links of the look, and then always these three lines:

```css
@import "../commera_standard/tailwind.input.css";
@import "../commera_standard/styles/look.css";
@source "../commera_standard";
```

`look.css` makes every grey, border, and text color of the page, in light and dark mode, from a few variables:

| Variable | Sets |
|---|---|
| `--hue` | The tint of the page and text, 0 to 360: red 25, orange 55, yellow 90, green 150, blue 250, purple 300, pink 350 |
| `--tint` | How strong that tint is. 0 is pure grey, 0.01 is quiet, 0.03 is clear. |
| `--paper` | Lightness of the page. 1 is white, 0.985 is soft, 0.955 is clearly colored. Do not go under 0.94. |
| `--brand`, `--on-brand` | Main buttons, and the text on them |
| `--accent`, `--on-accent` | The small strong color. Classes `bg-accent`, `text-on-accent`. |
| `--plate`, `--on-plate` | A deep full-width band. Classes `bg-plate`, `text-on-plate`. |
| `--heading-weight`, `--heading-tracking`, `--display-scale` | Heading style. `--display-scale` is 0.8 for quiet, 1.2 for loud. |
| `--corner-scale` | 0 is square, 1 is soft, 2 is very round. Set it in `[data-corners="Default"]`. |

Set strong colors in `:root`, then again in `[data-theme="dark"]`. Do not set `--surface-`, `--ink-`, or `--outline-` variables yourself.

### Fonts

Each look starts with its links to Google Fonts. Keep them above every other line of the file, or the browser ignores them. Write one `@import` for each font: a link with two fonts or two ranges (`..`) is refused. Link only the fonts that the theme uses.

| Use | Font and its part of the link |
|---|---|
| Quiet serif headings | `Cormorant`: `family=Cormorant:wght@300..700` |
| Warm serif headings | `Fraunces`: `family=Fraunces:wght@100..900` |
| Strong headings | `Bricolage Grotesque`: `family=Bricolage+Grotesque:wght@200..800` |
| Heavy headings and text | `Archivo`: `family=Archivo:wght@100..900` |
| Text | `Hanken Grotesk`: `family=Hanken+Grotesk:wght@100..900` |
| Text | `Host Grotesk`: `family=Host+Grotesk:wght@300..800` |
| Text and headings | `Instrument Sans`: `family=Instrument+Sans:wght@400..700` |
| Text and headings | `Albert Sans`: `family=Albert+Sans:wght@100..900` |
| Text | `Figtree`: `family=Figtree:wght@300..900` |

Another Google font works the same way. `InterVar` is always there and needs no link. Keep `"Commera Currency Signs"` in both font lists. When the user has their own font file, or does not want their shoppers' browsers to contact Google, attach the file and add a `@font-face` as in `SKILL.md`, with no link.

## 1. Quiet luxury

Jewelry, watches, leather, perfume. Paper page, large thin serif, square corners, much space.

```css
@import url("https://fonts.googleapis.com/css2?family=Cormorant:wght@300..700&display=swap");
@import url("https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@100..900&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", "Hanken Grotesk", InterVar, sans-serif;
	--font-heading: Cormorant, "Commera Currency Signs", serif;
}

:root {
	--hue: 75;
	--tint: 0.009;
	--paper: 0.97;
	--accent: oklch(0.42 0.095 28);
	--on-accent: oklch(0.98 0.005 75);
	--heading-weight: 500;
	--heading-tracking: -0.01em;
	--display-scale: 1.15;
	--section-gap: clamp(4.5rem, 9vw, 8.5rem);
}
[data-theme="dark"] {
	--accent: oklch(0.79 0.07 40);
	--on-accent: oklch(0.2 0.02 40);
}
[data-corners="Default"] {
	--corner-scale: 0;
}
```

Home: `statement` with a photo, `story`, `mosaic`, `featured_products`, `notes`.

## 2. Fashion editorial

Clothing with a changing catalog. White page, plum text, one hot accent, bold headings.

```css
@import url("https://fonts.googleapis.com/css2?family=Bricolage+Grotesque:wght@200..800&display=swap");
@import url("https://fonts.googleapis.com/css2?family=Host+Grotesk:wght@300..800&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", "Host Grotesk", InterVar, sans-serif;
	--font-heading: "Commera Currency Signs", "Bricolage Grotesque", InterVar, sans-serif;
}

:root {
	--hue: 345;
	--tint: 0.012;
	--paper: 1;
	--brand: oklch(0.285 0.085 345);
	--on-brand: oklch(0.99 0.005 345);
	--accent: oklch(0.54 0.185 36);
	--on-accent: oklch(1 0 0);
	--plate: oklch(0.285 0.085 345);
	--heading-weight: 600;
	--heading-tracking: -0.03em;
	--display-scale: 1.1;
}
[data-theme="dark"] {
	--brand: oklch(0.9 0.03 345);
	--on-brand: oklch(0.245 0.065 345);
	--accent: oklch(0.77 0.135 45);
	--on-accent: oklch(0.22 0.05 36);
	--plate: oklch(0.32 0.09 345);
}
[data-corners="Default"] {
	--corner-scale: 0.5;
}
```

Home: `statement`, `featured_products`, `mosaic`, `band`, `featured_products` with sale items.

## 3. Bold product

Electronics, audio, sports, tools. Light grey page, very heavy headings, one electric color.

```css
@import url("https://fonts.googleapis.com/css2?family=Archivo:wght@100..900&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", Archivo, InterVar, sans-serif;
	--font-heading: "Commera Currency Signs", Archivo, InterVar, sans-serif;
}

:root {
	--hue: 70;
	--tint: 0.003;
	--paper: 0.95;
	--brand: oklch(0.705 0.202 42);
	--on-brand: oklch(0.17 0.012 40);
	--accent: oklch(0.705 0.202 42);
	--on-accent: oklch(0.17 0.012 40);
	--plate: oklch(0.17 0.004 60);
	--heading-weight: 800;
	--heading-tracking: -0.045em;
	--display-scale: 1.25;
}
[data-theme="dark"] {
	--plate: oklch(0.25 0.004 60);
}
[data-corners="Default"] {
	--corner-scale: 1.5;
}
```

Home: `cover`, `featured_products`, `mosaic`, `band` in the accent color, `notes`.

## 4. Soft natural

Skincare, plants, home, baby. Sage page, deep green buttons, medium headings, butter accent.

```css
@import url("https://fonts.googleapis.com/css2?family=Instrument+Sans:wght@400..700&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", "Instrument Sans", InterVar, sans-serif;
	--font-heading: "Commera Currency Signs", "Instrument Sans", InterVar, sans-serif;
}

:root {
	--hue: 145;
	--tint: 0.016;
	--paper: 0.962;
	--brand: oklch(0.33 0.05 152);
	--on-brand: oklch(0.98 0.012 120);
	--accent: oklch(0.88 0.095 90);
	--on-accent: oklch(0.27 0.045 150);
	--plate: oklch(0.33 0.05 152);
	--heading-weight: 500;
	--heading-tracking: -0.025em;
	--display-scale: 0.95;
}
[data-theme="dark"] {
	--brand: oklch(0.86 0.06 140);
	--on-brand: oklch(0.22 0.04 152);
	--accent: oklch(0.86 0.095 90);
	--plate: oklch(0.29 0.036 155);
}
[data-corners="Default"] {
	--corner-scale: 1.4;
}
```

Home: `statement` with a photo, `mosaic`, `featured_products`, `story`, `notes`.

## 5. Big catalog

Grocery, general store, many departments. White page, cobalt links and buttons, small gaps, four in a row.

```css
@import url("https://fonts.googleapis.com/css2?family=Albert+Sans:wght@100..900&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", "Albert Sans", InterVar, sans-serif;
	--font-heading: "Commera Currency Signs", "Albert Sans", InterVar, sans-serif;
}

:root {
	--hue: 264;
	--tint: 0.003;
	--paper: 1;
	--brand: oklch(0.45 0.2 264);
	--on-brand: oklch(1 0 0);
	--accent: oklch(0.88 0.15 95);
	--on-accent: oklch(0.22 0.04 90);
	--plate: oklch(0.27 0.09 264);
	--heading-weight: 700;
	--heading-tracking: -0.02em;
	--display-scale: 0.8;
	--section-gap: clamp(2.25rem, 3.6vw, 3.5rem);
}
[data-theme="dark"] {
	--brand: oklch(0.76 0.115 264);
	--on-brand: oklch(0.2 0.05 264);
}
[data-corners="Default"] {
	--corner-scale: 0.5;
}
```

Home: `cover`, `mosaic`, `featured_products`, `featured_products` with sale items, `product_list`.

## 6. Warm and playful

A brand with a few products, food, gifts, children. Cream page, plum text, berry buttons, soft serif.

```css
@import url("https://fonts.googleapis.com/css2?family=Fraunces:wght@100..900&display=swap");
@import url("https://fonts.googleapis.com/css2?family=Figtree:wght@300..900&display=swap");

@theme inline {
	--font-sans: "Commera Currency Signs", Figtree, InterVar, sans-serif;
	--font-heading: "Commera Currency Signs", Fraunces, serif;
}

:root {
	--hue: 80;
	--tint: 0.02;
	--paper: 0.974;
	--brand: oklch(0.48 0.17 15);
	--on-brand: oklch(0.99 0.008 80);
	--accent: oklch(0.875 0.11 85);
	--on-accent: oklch(0.27 0.07 350);
	--plate: oklch(0.27 0.07 350);
	--on-plate: oklch(0.97 0.018 80);
	--heading-weight: 600;
	--heading-tracking: -0.03em;
	--display-scale: 1.05;
}
[data-theme="dark"] {
	--hue: 345;
	--brand: oklch(0.78 0.11 15);
	--on-brand: oklch(0.22 0.06 350);
	--plate: oklch(0.3 0.075 350);
}
[data-corners="Default"] {
	--corner-scale: 2;
}
```

Home: `statement`, `featured_products`, `notes`, `band`, `story`.

## Other moods

| Mood | Page `--hue` / `--tint` / `--paper` | Brand | Accent | Headings |
|---|---|---|---|---|
| Diwali | 70 / 0.018 / 0.97 | deep red `oklch(0.42 0.15 25)` | gold `oklch(0.8 0.13 82)` | Fraunces |
| Wedding, Ramadan | 85 / 0.012 / 0.975 | bottle green `oklch(0.36 0.07 160)` | gold `oklch(0.8 0.1 85)` | Cormorant |
| Winter sale | 250 / 0.01 / 0.98 | navy `oklch(0.32 0.09 260)` | red `oklch(0.55 0.2 25)` | Bricolage Grotesque |
| Summer | 95 / 0.02 / 0.985 | sea blue `oklch(0.46 0.11 235)` | lemon `oklch(0.9 0.15 100)` | Bricolage Grotesque |

In dark mode, use the same hue at lightness 0.78 to 0.85 with half the strength, and a near-black `--on-brand`.
