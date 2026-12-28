# Design

A store page has one job: make the products look worth buying. The products bring the color. The theme gives them a calm, distinct place.

## Start with one idea

Write one sentence before any code: what a shopper should feel, and the one thing they will remember, such as "a paper-colored gallery with very large serif titles". Every choice follows it. When a choice does not serve the sentence, take it out.

## Color

- One page color, one text color, one brand color for buttons, and one accent used in one or two places. Not more.
- Tint the greys toward the mood with `--hue` and `--tint`. Pure grey beside a warm brand color looks unfinished. Keep `--tint` between 0.005 and 0.03.
- Use strong color in large, few areas: one full-width band beats ten colored buttons.
- `--on-brand`, `--on-accent`, and `--on-plate` sit on their color and need a contrast of 4.5 to 1. On yellow, gold, orange, lime, and pastels, use near-black. On deep red, green, navy, and plum, use near-white.
- Dark mode is its own palette. Make the brand color lighter (`oklch` lightness 0.7 to 0.85) with near-black `--on-brand`, or keep it deep with white text. Do not leave a dark brand color on a dark page.

## Type

- One family with two weights, or one display font with one text font. Never three.
- Make a clear jump in size. The first heading is large (`display`), section titles are much smaller, and body text is 15 to 18px. Do not put four similar sizes on one page.
- Tighten large headings with `--heading-tracking`. Never tighten body text.
- Keep a heading to about 14 characters a line (`max-w-[14ch]`) and a paragraph to 45 to 60 (`max-w-[52ch]`).
- Uppercase is for labels of one to three words.

## Layout

- Left-align text by default. Center only a short statement or a formal look, not the whole page.
- Give sections different shapes: a full-width band, then a grid, then text beside a photo. The same centered title over three cards, again and again, is the clearest sign of a generic page.
- Space separates sections. Do not add a border, a shadow, and a background to do the same work.
- One main button in each section.
- On a grid, let one item be larger than the others when it deserves it.

## Photos

- You cannot make images. Use photos from the user, or products and collections of the store. Never link to an image on another website.
- A photo from the store has an unknown crop. Give it a fixed ratio with `object-cover`, and put a dark gradient behind white text.
- Every section must look finished without a photo. Use type and color, never a grey box.
- Shapes made with CSS are fine when they are simple: a band, a circle, an arch, a fine pattern. Do not draw people, objects, or scenes.

## Motion

Use little. A hover may move an image by 3% or a button by a few pixels, in 200 to 300 ms. `animate-rise` is for the first heading only. Nothing blinks, bounces, or moves without end.

## Words

- Write for this store. "Hand-block printed in Jaipur" is better than "Elevate your style". Use only facts the user or the product data gave you.
- Never invent a review, rating, customer count, discount, delivery promise, award, or founding year. Leave the text out and ask.
- Headings are two to six words. Buttons say what happens: "Shop kurtas", not "Learn more".
- Text in a section's settings is in the store's language.

## Signs of a generic page

Take these out: a purple to blue gradient, glass cards, a glow, emoji as icons, a row of three cards with icons that says "Quality, Fast delivery, Support", a small label above every heading, every corner very round, everything centered, and text on a photo without a dark layer.

## Before you finish

- [ ] The first section says what the store sells, and has one button.
- [ ] Products are visible in the first or second section.
- [ ] No two sections next to each other have the same shape.
- [ ] The accent color appears in one or two places.
- [ ] Each strong color has a dark mode value and readable text on it.
- [ ] At 390px width: one column or two, no text under 12px, and headings that wrap without going off the page.
- [ ] Only logical classes (`ms-`, `ps-`, `start-`, `text-start`), so an Arabic page mirrors.
- [ ] Every claim in the text is true, and no text is an instruction to the merchant.
