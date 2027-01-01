## v16.0.0

### What's Changed
* feat(commera_standard): redesign gift cards from product page to order page by @Rl0007 in https://github.com/bwhtech/commera/pull/1038
* feat(skills): add a plugin development skill for coding agents by @Rl0007 in https://github.com/bwhtech/commera/pull/1040
* fix(storefront): follow the size attribute order by @Rl0007 in https://github.com/bwhtech/commera/pull/1030
* feat(website): add five Commera wins to the Shopify comparison by @NagariaHussain in https://github.com/bwhtech/commera/pull/1043
* fix(compat): make Commera install on ERPNext 16 again by @gajjug004 in https://github.com/bwhtech/commera/pull/1041
* fix(import): sell at the plain price when the sale price is empty by @Rl0007 in https://github.com/bwhtech/commera/pull/1045
* fix(gift-cards): need a picked date before saving the expiration date by @Rl0007 in https://github.com/bwhtech/commera/pull/1050
* fix(emails): show the rounding line in order emails by @Rl0007 in https://github.com/bwhtech/commera/pull/1051
* fix(orders): show a store page for a replaced order link by @Rl0007 in https://github.com/bwhtech/commera/pull/1049
* fix(orders): list product discounts in order summaries by @Rl0007 in https://github.com/bwhtech/commera/pull/1047
* test(cart): give the empty cart link test its own request by @Rl0007 in https://github.com/bwhtech/commera/pull/1053
* fix(cart): open the sign-in page from check out when guest checkout is off by @Rl0007 in https://github.com/bwhtech/commera/pull/1054
* fix(checkout): say why cash on delivery is refused for a gift card cart by @Rl0007 in https://github.com/bwhtech/commera/pull/1056
* fix(storefront): record checkout start on commera standard by @Rl0007 in https://github.com/bwhtech/commera/pull/1060
* fix(pages): point owners to the draft that holds a page title by @Rl0007 in https://github.com/bwhtech/commera/pull/1061
* fix(website): show AI agents immediately after the homepage hero by @NagariaHussain in https://github.com/bwhtech/commera/pull/1062
* ci: build a fresh test site each year by @Rl0007 in https://github.com/bwhtech/commera/pull/1066
* fix(checkout): create the cod charge account for the store by @Rl0007 in https://github.com/bwhtech/commera/pull/1044
* fix(analytics): refuse to turn on ga4 or meta without an id by @Rl0007 in https://github.com/bwhtech/commera/pull/1048
* fix(orders): load refund chains on frappe 16 by @Rl0007 in https://github.com/bwhtech/commera/pull/1046
* fix(stock): hold stock for unconfirmed cash on delivery orders by @Rl0007 in https://github.com/bwhtech/commera/pull/1052
* feat(orders): start the refund amount at the returned items' value by @Rl0007 in https://github.com/bwhtech/commera/pull/1055
* style: remove added comments and docstrings by @Rl0007 in https://github.com/bwhtech/commera/pull/1063
* fix(orders): stop treating gift-card-only orders as shipments by @Rl0007 in https://github.com/bwhtech/commera/pull/1058
* fix(gift-cards): keep gift cards untaxed when a tax account is added later by @Rl0007 in https://github.com/bwhtech/commera/pull/1059
* fix: name the demo storefront "Demo Store" by @NagariaHussain in https://github.com/bwhtech/commera/pull/1071
* feat(orders): let store owners cancel an order from the dashboard by @Rl0007 in https://github.com/bwhtech/commera/pull/1067
* fix(orders): name the short product when packing or shipping by @Rl0007 in https://github.com/bwhtech/commera/pull/1069
* fix(auth): send a sign-in code to guests who have an order by @Rl0007 in https://github.com/bwhtech/commera/pull/1070
* feat(taxes): add a tax rate without leaving commera settings by @Rl0007 in https://github.com/bwhtech/commera/pull/1072
* feat(wholesale): email the customer when wholesale access is approved by @Rl0007 in https://github.com/bwhtech/commera/pull/1076
* fix(cart): warn when stock falls below the cart quantity by @Rl0007 in https://github.com/bwhtech/commera/pull/1068
* fix(catalog): keep the merchant's order for options other than size by @Rl0007 in https://github.com/bwhtech/commera/pull/1064
* fix(wholesale): state the cash on delivery fee on quotes and quote emails by @Rl0007 in https://github.com/bwhtech/commera/pull/1074
* fix(emails): email the shopper when a manual refund is recorded by @Rl0007 in https://github.com/bwhtech/commera/pull/1073
* fix(orders): say a short order can be split by @Rl0007 in https://github.com/bwhtech/commera/pull/1077
* fix(orders): treat store pickup orders as pickups, not deliveries by @Rl0007 in https://github.com/bwhtech/commera/pull/1075
* test(emails): ignore jobs left in the queue by earlier tests by @Rl0007 in https://github.com/bwhtech/commera/pull/1080
* feat(headless): add @commera/sdk and Astro storefront starter by @NagariaHussain in https://github.com/bwhtech/commera/pull/1078
* fix(orders): close orders refunded in full before they ship by @Rl0007 in https://github.com/bwhtech/commera/pull/1079
* fix(checkout): show gateway changes on every server process by @Rl0007 in https://github.com/bwhtech/commera/pull/1065
* fix(refunds): retry a refund that clashes with another before any payout by @Rl0007 in https://github.com/bwhtech/commera/pull/1082

### New Contributors
* @gajjug004 made their first contribution in https://github.com/bwhtech/commera/pull/1041

**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.7...v16.0.0

## v16.0.0-rc.7

### What's Changed
* fix(demo): add the gray color before creating demo products by @Rl0007 in https://github.com/bwhtech/commera/pull/1004
* feat: show "From" on cards whose variants differ in price by @NagariaHussain in https://github.com/bwhtech/commera/pull/1005
* fix: keep each gift card amount at its own price by @NagariaHussain in https://github.com/bwhtech/commera/pull/1006
* docs(website): fill in the changelog through v16.0.0-rc.6 by @NagariaHussain in https://github.com/bwhtech/commera/pull/1007
* fix(deps): move the dashboard yarn lock to a patched Vite by @NagariaHussain in https://github.com/bwhtech/commera/pull/1008
* feat(website): add an illustrated index of Commera features by @NagariaHussain in https://github.com/bwhtech/commera/pull/1010
* fix(website): prevent overlapping links in the mobile footer by @NagariaHussain in https://github.com/bwhtech/commera/pull/1012
* feat(gift-cards): ask for the HSN code when creating a gift card product by @NagariaHussain in https://github.com/bwhtech/commera/pull/1013
* fix(gift-cards): cover estimated tax, and keep used cards out of refunds by @NagariaHussain in https://github.com/bwhtech/commera/pull/1009
* feat(website): add the Sell to businesses feature page by @NagariaHussain in https://github.com/bwhtech/commera/pull/1015
* fix(website): show retail and bulk orders on the business social card by @NagariaHussain in https://github.com/bwhtech/commera/pull/1019
* fix(accounts): read company default accounts from the new ERPNext table by @Rl0007 in https://github.com/bwhtech/commera/pull/1021
* ci(review): let the claude-review label check out fork pull requests by @Rl0007 in https://github.com/bwhtech/commera/pull/1020
* refactor(commera): merge the commera ecommerce module into commera by @Rl0007 in https://github.com/bwhtech/commera/pull/1001
* fix: align microcopy and behavior across dashboard, storefront, and emails by @NagariaHussain in https://github.com/bwhtech/commera/pull/1014
* feat(website): simplify navigation and highlight who Commera is for by @NagariaHussain in https://github.com/bwhtech/commera/pull/1023
* docs(website): show gift cards as included on the Shopify comparison by @mainshivam in https://github.com/bwhtech/commera/pull/1031
* refactor: move the root modules into domain packages by @NagariaHussain in https://github.com/bwhtech/commera/pull/1024
* refactor!: serve every theme from one storefront API by @NagariaHussain in https://github.com/bwhtech/commera/pull/1025
* refactor!: split events from their channels by @NagariaHussain in https://github.com/bwhtech/commera/pull/1027
* refactor: move each setup step to its domain by @NagariaHussain in https://github.com/bwhtech/commera/pull/1028
* refactor: put checkout behind one interface by @NagariaHussain in https://github.com/bwhtech/commera/pull/1029
* feat(website): add the gift cards feature page by @NagariaHussain in https://github.com/bwhtech/commera/pull/1032
* refactor: move the leftover folders into their domains by @NagariaHussain in https://github.com/bwhtech/commera/pull/1033
* refactor: share one product listing between both kinds of theme by @NagariaHussain in https://github.com/bwhtech/commera/pull/1034
* feat(push): name the products in order notifications by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/1016
* feat(push): show the first product's photo in order notifications by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/1017
* feat(cloud): add a Commera Cloud panel to the dashboard settings by @NagariaHussain in https://github.com/bwhtech/commera/pull/1036


**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.6...v16.0.0-rc.7

## v16.0.0-rc.6

### What's Changed
* fix(mobile): use the first Commera Mobile client, not the newest by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/941
* feat(storefront): show one product filter per attribute by @Rl0007 in https://github.com/bwhtech/commera/pull/909
* feat(themes): keep theme files in desk and teach flow to build themes by @Rl0007 in https://github.com/bwhtech/commera/pull/902
* docs(readme): match commera.app and use Commera Standard screenshots by @Rl0007 in https://github.com/bwhtech/commera/pull/925
* docs(readme): remove table borders and add the animated plugin card by @Rl0007 in https://github.com/bwhtech/commera/pull/961
* chore(demo): remove Summer banner and sample text by @Rl0007 in https://github.com/bwhtech/commera/pull/926
* docs(readme): center demo and signup buttons below the badges by @NagariaHussain in https://github.com/bwhtech/commera/pull/962
* fix: pre-launch hardening for checkout, orders, storefront, dashboard, and security by @NagariaHussain in https://github.com/bwhtech/commera/pull/960
* feat(website): add a report page and terms for the mobile app by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/969
* fix(website): send the report form to a Frappe server script by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/970
* docs(website): cover the mobile app in the data deletion steps by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/971
* feat(plugins): build custom plugins from Studio apps by @NagariaHussain in https://github.com/bwhtech/commera/pull/924
* perf(onboarding): defer post-setup tasks, pre-seed defaults, and remove duplicate writes by @NagariaHussain in https://github.com/bwhtech/commera/pull/975
* fix(dashboard): use the Frappe Flow and ERPNext Stock rail icons by @NagariaHussain in https://github.com/bwhtech/commera/pull/976
* fix: support PostgreSQL across queries, transactions, and tests by @NagariaHussain in https://github.com/bwhtech/commera/pull/974
* feat(gift-cards): native gift card system by @NagariaHussain in https://github.com/bwhtech/commera/pull/953
* fix(menus): accept fragment links such as "#" in menu and footer URLs by @NagariaHussain in https://github.com/bwhtech/commera/pull/978
* feat(flow): add merchant skills for products, orders, discounts and store setup by @Rl0007 in https://github.com/bwhtech/commera/pull/973
* feat(flow): cover more store features in the merchant skills by @Rl0007 in https://github.com/bwhtech/commera/pull/982
* feat(website): add the Customisations Pro Max tour and Markdown page by @NagariaHussain in https://github.com/bwhtech/commera/pull/984
* fix(theme-editor): show only the product fields in use and keep row menus in place by @Rl0007 in https://github.com/bwhtech/commera/pull/986
* feat(website): add an ecommerce page for India by @NagariaHussain in https://github.com/bwhtech/commera/pull/979
* fix(website): show the delivery scooter and GST invoice on the India social card by @NagariaHussain in https://github.com/bwhtech/commera/pull/987
* fix(theme-editor): align the section tree and make the editor work on phones by @NagariaHussain in https://github.com/bwhtech/commera/pull/988
* ci: skip the server tests when only the dashboard changes by @NagariaHussain in https://github.com/bwhtech/commera/pull/989
* feat(flow): design new themes by chat by @Rl0007 in https://github.com/bwhtech/commera/pull/985
* feat(dashboard): regroup the sidebar and move phone search to the bottom bar by @mainshivam in https://github.com/bwhtech/commera/pull/983
* feat(products): pick a color for new color values while adding a product by @Rl0007 in https://github.com/bwhtech/commera/pull/993
* feat(users): add users, store-branded invites, and profile settings by @Rl0007 in https://github.com/bwhtech/commera/pull/994
* feat(themes): install and delete themes from the themes page by @Rl0007 in https://github.com/bwhtech/commera/pull/991
* feat(discounts): redesign the list, create, and details screens by @NagariaHussain in https://github.com/bwhtech/commera/pull/995
* feat(menus): show the list, entries, and details in one split layout by @NagariaHussain in https://github.com/bwhtech/commera/pull/997
* fix(themes): keep installs running after a refresh and open installed themes by @Rl0007 in https://github.com/bwhtech/commera/pull/996
* style(themes): polish the themes list and theme details pages by @Rl0007 in https://github.com/bwhtech/commera/pull/1000
* feat(themes): publish and preview a theme from the editor by @Rl0007 in https://github.com/bwhtech/commera/pull/998
* fix(tests): set a login manager in routing tests by @Rl0007 in https://github.com/bwhtech/commera/pull/1002
* feat(settings): add about page with versions and latest release by @Rl0007 in https://github.com/bwhtech/commera/pull/963


**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.5...v16.0.0-rc.6

## v16.0.0-rc.5

### What's Changed
* feat(dashboard): set low-stock level for each variant by @mainshivam in https://github.com/bwhtech/commera/pull/932
* feat(mobile): set up the app's OAuth client and let the app discover it by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/934
* fix(deps): write the builder version so frappe cloud can read it by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/938
* fix(mobile): drop is_dynamic_client filter for Frappe 16 compatibility by @NagariaHussain in https://github.com/bwhtech/commera/pull/939


**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.4...v16.0.0-rc.5

## v16.0.0-rc.4

### What's Changed
* feat(analytics): replace the reports with Frappe Insights dashboards by @NagariaHussain in https://github.com/bwhtech/commera/pull/923
* feat(push): notify phones about orders and low stock by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/903
* fix(api): declare methods and rate limits on guest endpoints by @Rl0007 in https://github.com/bwhtech/commera/pull/928
* feat(cloud): link Frappe Cloud sites to Commera Cloud by default by @NagariaHussain in https://github.com/bwhtech/commera/pull/929
* docs(website): name who hosts Commera Cloud in the privacy policy by @NagariaHussain in https://github.com/bwhtech/commera/pull/930
* fix(dashboard): hint that option values can be created by @mainshivam in https://github.com/bwhtech/commera/pull/927
* fix: run on Frappe 16 again by @NagariaHussain in https://github.com/bwhtech/commera/pull/933
* fix(deps): require ERPNext 16.55.0 or newer by @bivo-dev in https://github.com/bwhtech/commera/pull/921

### New Contributors
* @mainshivam made their first contribution in https://github.com/bwhtech/commera/pull/927
* @bivo-dev made their first contribution in https://github.com/bwhtech/commera/pull/921

**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.3...v16.0.0-rc.4

## v16.0.0-rc.3

### What's Changed
* fix(deps): require Frappe develop for automation actions by @NagariaHussain in https://github.com/bwhtech/commera/pull/900
* fix(auth): send shopper codes ahead of other jobs and run e2e on releases by @Rl0007 in https://github.com/bwhtech/commera/pull/897
* feat(dashboard): revamp Home store launch hero section by @NagariaHussain in https://github.com/bwhtech/commera/pull/901
* docs(website): add the mobile app to the privacy policy by @vishwajeet-13 in https://github.com/bwhtech/commera/pull/905
* fix(commerce): prevent duplicate return credits and stale refund and checkout actions by @NagariaHussain in https://github.com/bwhtech/commera/pull/907
* fix(b2b): require the confirmed quote and total for cash on delivery by @NagariaHussain in https://github.com/bwhtech/commera/pull/906
* feat(website): add the Commera vs Shopify comparison page by @NagariaHussain in https://github.com/bwhtech/commera/pull/904
* feat(website): redraw the Shopify comparison social card by @NagariaHussain in https://github.com/bwhtech/commera/pull/914
* ci: skip app jobs when only root docs change by @NagariaHussain in https://github.com/bwhtech/commera/pull/916
* ci(release): backport labelled pull requests to version-16 by @Rl0007 in https://github.com/bwhtech/commera/pull/898
* chore(deps-dev): bump vite from 5.4.21 to 6.4.6 in /core_plugins by @dependabot[bot] in https://github.com/bwhtech/commera/pull/889
* fix(website): match the Shopify comparison to US visitors and serve all Markdown by @NagariaHussain in https://github.com/bwhtech/commera/pull/917
* fix(website): keep the calculator in place when the country changes by @NagariaHussain in https://github.com/bwhtech/commera/pull/918
* fix(automations): send reminders only for payable wholesale quotes by @NagariaHussain in https://github.com/bwhtech/commera/pull/911
* fix(b2b): validate wholesale delivery and tax before taking payment by @NagariaHussain in https://github.com/bwhtech/commera/pull/912
* fix(checkout): place zero-balance orders without contacting a gateway by @NagariaHussain in https://github.com/bwhtech/commera/pull/910
* fix(storefront): show refunds and receipts on order confirmation by @NagariaHussain in https://github.com/bwhtech/commera/pull/913
* Start each parcel’s return window when it is delivered by @NagariaHussain in https://github.com/bwhtech/commera/pull/915

### New Contributors
* @vishwajeet-13 made their first contribution in https://github.com/bwhtech/commera/pull/905

**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.2...v16.0.0-rc.3

## v16.0.0-rc.2

### What's Changed
* feat(checkout): add automated abandoned checkout recovery emails by @NagariaHussain in https://github.com/bwhtech/commera/pull/886
* feat(catalog): raise variant cap to 10,000 with long-queue progress by @NagariaHussain in https://github.com/bwhtech/commera/pull/885
* feat(dashboard): add Automations list and visual workflow builder by @NagariaHussain in https://github.com/bwhtech/commera/pull/887
* feat(automations): add commerce events, actions, relationships, and starter templates by @NagariaHussain in https://github.com/bwhtech/commera/pull/888
* ci(release): publish releases from the changelog by @Rl0007 in https://github.com/bwhtech/commera/pull/895
* feat(taxes): start new stores with taxes on and nil-rated products by @Rl0007 in https://github.com/bwhtech/commera/pull/890
* feat(checkout): show the gst amount before an address is picked by @Rl0007 in https://github.com/bwhtech/commera/pull/891


**Full Changelog**: https://github.com/bwhtech/commera/compare/v16.0.0-rc.1...v16.0.0-rc.2
