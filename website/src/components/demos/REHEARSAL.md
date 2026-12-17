# Landing page animations

The hero follows StageShow’s payout-flow study. The Test Cart takes the changing total from table-edit, and the ERP example pairs an invoice with a stock count as in story. The Helpdesk scene borrows the reply and delivery confirmation from messages. All four use the site’s existing Astro components and CSS. The examples use illustrative data.

| Scene | Action | Final state |
| --- | --- | --- |
| Shop | A $217.60 order arrives, clears payment and adds to revenue. | $12,480.00 and a completed chart |
| Discounts | WELCOME15 takes $19.20 off a $128 jacket. | $108.80 in the Test Cart |
| ERPNext | A sales order becomes a paid invoice and stock falls by one. | $134.40 paid and 23 units in stock |
| Helpdesk | Maya asks about two missing mugs. Priya finds parcel 2 of 3 and sends the UPS tracking link. | The ticket changes from Open to Replied. |

Each plays once on entering the viewport and pauses if scrolled away or when the tab is hidden. Reload a section to see it again. With reduced motion or JavaScript disabled, the final state is visible immediately.

## Checks

- Reviewed timed captures at 390px in dark mode and 1440px in light mode. Checked layout from 320px through 1440px in Chromium, Firefox and WebKit, including the tablet breakpoints, keyboard navigation, expanding discounts, reduced motion and disabled JavaScript.
- The visual review caught clipped background copy under the mobile cart, small mobile shop labels and missing images during early ERP frames. The cart now fades the background at the bottom, labels have minimum sizes and playback waits for images inside the scene to decode.
- StageShow’s film tool needed a temporary stage marker on each native scene. The cart and wide hero passed its layout gate. The phone hero and ERP did not. The tool interpreted the wrapped calls to action as overlapping and the angled jacket photo as a tall text row. It also flagged the floating cards’ edge spacing. The full-page captures showed the buttons on separate lines, the cards inside the viewport and the stacked artwork visible. Kept the existing compositions.
- Early captures showed a hard edge on rolling text. Shorter travel and a fade now let each character move without a clipping mask. The automated recordings had sampling gaps. The checks do not establish uninterrupted frame delivery or performance on physical phones.

## Helpdesk

The thread grows in place over the real ticket. The customer portraits and initial Open badge are aligned to the current Helpdesk screenshots. Recheck both crops whenever those images change. Expanding the ticket shows the original screenshot.

- Checked the deep link, the timing of the reply and receipt, keyboard activation, Escape and focus return for the ticket, and the Learn more link to Frappe Helpdesk. Tested 320–1440px, both themes, reduced motion and disabled JavaScript in Chromium, WebKit and Firefox.
- Review caught the screenshot showing Replied before the reply appeared. The original badge is now revealed with Sent. Retook the dark desktop captures after the images loaded.
- The outer layout check compared the screenshot to the entire two-column section and flagged unequal margins. The animation check uses the screenshot itself as the frame. The recordings had sampling gaps, so timed frames and browser checks supplement the automated result.
