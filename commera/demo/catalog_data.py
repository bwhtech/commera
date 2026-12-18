"""Static catalog, swatches, customers, and editorial content for the Kora & Loom demo store."""

from __future__ import annotations

IMG_ROOT = "/assets/commera/images/demo/kora_loom"

COLOR_SWATCHES = {
	"Ivory": ("IVR", "#F4EFE6"),
	"Indigo": ("IND", "#263B59"),
	"Terracotta": ("TRC", "#B55239"),
	"Sage": ("SGE", "#8A9B83"),
	"Ochre": ("OCH", "#C88F32"),
	"Charcoal": ("CHR", "#35383B"),
	"Sand": ("SND", "#D6C6B2"),
	"Bone": ("BNE", "#EFECE6"),
	"Forest": ("FRS", "#2B4635"),
	"Tan": ("TAN", "#A86839"),
	"Espresso": ("ESP", "#4A3224"),
	"Black": ("BLK", "#1D1E20"),
	"Olive": ("OLV", "#5A6245"),
	"Speckled Cream": ("SCR", "#EAE3D5"),
	"Matte Slate": ("MSL", "#474B4F"),
	"Oatmeal": ("OAT", "#DDD5C7"),
	"Rust": ("RST", "#9E472D"),
}

ALL_SIZES = (
	("XS", "XS"),
	("S", "S"),
	("M", "M"),
	("L", "L"),
	("XL", "XL"),
	("300ml", "300M"),
	("600ml", "600M"),
	("Single", "SGL"),
	("Queen", "QUN"),
	("250g", "250G"),
	("500g", "500G"),
	("1kg", "1KG"),
	("100g", "100G"),
	("100ml", "100M"),
	("200ml", "200M"),
	("One Size", "OS"),
)

COLLECTIONS = (
	{
		"name": "Apparel",
		"description": "Handloom linen overshirts, organic khadi camp shirts, and breathable cotton silhouettes.",
		"image": f"{IMG_ROOT}/linen-overshirt-ivory.webp",
	},
	{
		"name": "Bags & Leather",
		"description": "Vegetable-tanned studio totes and waxed canvas weekenders built to patina over decades.",
		"image": f"{IMG_ROOT}/leather-tote-tan.webp",
	},
	{
		"name": "Home & Tableware",
		"description": "Wheel-thrown studio stoneware, hand-loomed throws, and forged solid brass objects.",
		"image": f"{IMG_ROOT}/stoneware-pourover-cream.webp",
	},
	{
		"name": "Pantry & Brew",
		"description": "Small-batch Chikmagalur single-estate Arabica coffee and first-flush Darjeeling teas.",
		"image": f"{IMG_ROOT}/coffee-chikmagalur.webp",
	},
	{
		"name": "Bath & Botanicals",
		"description": "Cold-pressed Mysore sandalwood and wild vetiver apothecary blends.",
		"image": f"{IMG_ROOT}/body-oil-sandalwood.webp",
	},
)

# Products span multi-option (Color x Size / Color x Capacity), single-option (Color only or Pack Size
# with tiered prices), and simple single-SKU items — each with an 8-digit HSN code and India GST slab.
PRODUCTS = (
	{
		"title": "Handloom Linen Overshirt",
		"category": "Apparel",
		"description": (
			"<p>Woven on pit looms in West Bengal from 100% long-staple flax linen. "
			"Cut with a relaxed utility silhouette, twin chest patch pockets, and sustainably harvested corozo nut buttons.</p>"
			"<ul><li>210 GSM washed slub linen — softens with every wash</li>"
			"<li>Pre-shrunk and enzyme-washed in small batches</li>"
			"<li>Machine wash cold, line dry in shade</li></ul>"
		),
		"hsn": "62052000",
		"gst_rate": 12,
		"options": [
			{"attribute": "Color", "values": ["Ivory", "Indigo", "Terracotta"]},
			{"attribute": "Size", "values": ["S", "M", "L", "XL"]},
		],
		"price": 3499,
		"sale_price": 2999,
		"wholesale_price": 2199,
		"images": {
			"Ivory": [f"{IMG_ROOT}/linen-overshirt-ivory.webp"],
			"Indigo": [f"{IMG_ROOT}/linen-overshirt-indigo.webp"],
			"Terracotta": [f"{IMG_ROOT}/linen-overshirt-terracotta.webp"],
		},
		"stock": 28,
		"sold_out_skus": [("Terracotta", "XL")],
	},
	{
		"title": "Organic Khadi Camp Collar Shirt",
		"category": "Apparel",
		"description": (
			"<p>Hand-spun and hand-woven organic khadi cotton from Gujarat artisans. "
			"Designed with an open camp collar and boxy drape suited for humid coastal afternoons.</p>"
			"<ul><li>100% unbleached organic khadi cotton (145 GSM)</li>"
			"<li>Natural plant-derived dyes with subtle tonal variation</li>"
			"<li>Mother-of-pearl buttons and side hem vents</li></ul>"
		),
		"hsn": "62052000",
		"gst_rate": 12,
		"options": [
			{"attribute": "Color", "values": ["Sage", "Ochre", "Charcoal"]},
			{"attribute": "Size", "values": ["S", "M", "L", "XL"]},
		],
		"price": 2699,
		"sale_price": None,
		"wholesale_price": 1849,
		"images": {
			"Sage": [f"{IMG_ROOT}/khadi-shirt-sage.webp"],
			"Ochre": [f"{IMG_ROOT}/khadi-shirt-ochre.webp"],
			"Charcoal": [f"{IMG_ROOT}/khadi-shirt-charcoal.webp"],
		},
		"stock": 24,
	},
	{
		"title": "Relaxed Cotton Poplin Midi Dress",
		"category": "Apparel",
		"description": (
			"<p>Architectural crisp organic cotton poplin midi dress featuring a mandarin collar, "
			"concealed placket, deep side pockets, and gentle waist gathers.</p>"
			"<ul><li>100% GOTS-certified organic cotton poplin</li>"
			"<li>French seams throughout for clean drape and durability</li>"
			"<li>Made in our Bengaluru atelier</li></ul>"
		),
		"hsn": "62044290",
		"gst_rate": 12,
		"options": [
			{"attribute": "Color", "values": ["Sand", "Terracotta"]},
			{"attribute": "Size", "values": ["XS", "S", "M", "L"]},
		],
		"price": 4299,
		"sale_price": 3699,
		"wholesale_price": 2699,
		"images": {
			"Sand": [f"{IMG_ROOT}/poplin-dress-sand.webp"],
			"Terracotta": [f"{IMG_ROOT}/poplin-dress-terracotta.webp"],
		},
		"stock": 18,
	},
	{
		"title": "Heavyweight Combed Cotton Tee",
		"category": "Apparel",
		"description": (
			"<p>Substantial 260 GSM ring-spun combed organic cotton crewneck knit in Tiruppur. "
			"Built with a dense 1x1 ribbed neckline that never loses its structure.</p>"
			"<ul><li>260 GSM organic cotton jersey — opaque and structured</li>"
			"<li>Garment-dyed for a soft, lived-in surface</li>"
			"<li>5% GST essential apparel slab</li></ul>"
		),
		"hsn": "61091000",
		"gst_rate": 5,
		"options": [
			{"attribute": "Color", "values": ["Bone", "Forest", "Charcoal"]},
			{"attribute": "Size", "values": ["S", "M", "L", "XL"]},
		],
		"price": 999,
		"sale_price": None,
		"wholesale_price": 649,
		"images": {
			"Bone": [f"{IMG_ROOT}/cotton-tee-bone.webp"],
			"Forest": [f"{IMG_ROOT}/cotton-tee-forest.webp"],
			"Charcoal": [f"{IMG_ROOT}/cotton-tee-charcoal.webp"],
		},
		"stock": 45,
	},
	{
		"title": "Studio Stoneware Pour-Over Set",
		"category": "Home & Tableware",
		"description": (
			"<p>Hand-thrown on the wheel in Pondicherry using iron-rich local clay and glazed in a tactile satin finish. "
			"Includes a spiral-ribbed cone dripper seated flush over a matching ribbed serving carafe.</p>"
			"<ul><li>High-fired at 1240°C — dishwasher and microwave safe</li>"
			"<li>Compatible with standard V60 01 (300ml) and 02 (600ml) paper filters</li></ul>"
		),
		"hsn": "69120010",
		"gst_rate": 12,
		"options": [
			{"attribute": "Color", "values": ["Speckled Cream", "Matte Slate"]},
			{"attribute": "Size", "values": ["300ml", "600ml"]},
		],
		"price": 2499,
		"sale_price": 2199,
		"wholesale_price": 1549,
		"size_prices": {
			"300ml": (2199, 1899, 1399),
			"600ml": (2699, 2399, 1699),
		},
		"images": {
			"Speckled Cream": [f"{IMG_ROOT}/stoneware-pourover-cream.webp"],
			"Matte Slate": [f"{IMG_ROOT}/stoneware-pourover-slate.webp"],
		},
		"stock": 22,
	},
	{
		"title": "Hand-Loomed Waffle Throw Blanket",
		"category": "Home & Tableware",
		"description": (
			"<p>Generous honeycomb waffle weave hand-loomed in Karur from unbleached organic cotton yarns, "
			"finished with hand-knotted tassels along both ends.</p>"
			"<ul><li>420 GSM breathable year-round warmth</li>"
			"<li>Single (130 x 180 cm) and Queen (210 x 230 cm)</li></ul>"
		),
		"hsn": "63013000",
		"gst_rate": 12,
		"options": [
			{"attribute": "Color", "values": ["Oatmeal", "Rust"]},
			{"attribute": "Size", "values": ["Single", "Queen"]},
		],
		"price": 3899,
		"sale_price": None,
		"wholesale_price": 2499,
		"size_prices": {
			"Single": (3299, None, 2149),
			"Queen": (4499, None, 2899),
		},
		"images": {
			"Oatmeal": [f"{IMG_ROOT}/waffle-throw-oatmeal.webp"],
			"Rust": [f"{IMG_ROOT}/waffle-throw-rust.webp"],
		},
		"stock": 16,
	},
	{
		"title": "Full-Grain Leather Studio Tote",
		"category": "Bags & Leather",
		"description": (
			"<p>Architectural everyday carry cut from full-grain vegetable-tanned buffalo hide in Kanpur. "
			"Reinforced with hand-peened solid brass rivets and sized to fit a 16-inch laptop upright.</p>"
			"<ul><li>Single-option showcase: choose your leather finish</li>"
			"<li>Unlined raw suede interior with suspended zip pocket</li>"
			"<li>18% GST leather goods slab</li></ul>"
		),
		"hsn": "42022110",
		"gst_rate": 18,
		"options": [
			{"attribute": "Color", "values": ["Tan", "Espresso", "Black"]},
		],
		"price": 6999,
		"sale_price": 5999,
		"wholesale_price": 4299,
		"images": {
			"Tan": [f"{IMG_ROOT}/leather-tote-tan.webp"],
			"Espresso": [f"{IMG_ROOT}/leather-tote-espresso.webp"],
			"Black": [f"{IMG_ROOT}/leather-tote-black.webp"],
		},
		"stock": 14,
	},
	{
		"title": "Waxed Canvas Weekend Duffle",
		"category": "Bags & Leather",
		"description": (
			"<p>Water-repellent 18oz dry-waxed cotton canvas paired with full-grain bridle leather straps, "
			"solid cast-brass hardware, and a wide YKK Excella dual zipper.</p>"
			"<ul><li>42L cabin-compliant weekend volume</li>"
			"<li>Detachable padded shoulder strap included</li></ul>"
		),
		"hsn": "42022110",
		"gst_rate": 18,
		"options": [
			{"attribute": "Color", "values": ["Olive", "Charcoal"]},
		],
		"price": 5499,
		"sale_price": None,
		"wholesale_price": 3599,
		"images": {
			"Olive": [f"{IMG_ROOT}/canvas-duffle-olive.webp"],
			"Charcoal": [f"{IMG_ROOT}/canvas-duffle-charcoal.webp"],
		},
		"stock": 12,
	},
	{
		"title": "Chikmagalur Single-Estate Coffee",
		"category": "Pantry & Brew",
		"description": (
			"<p>Washed SLN.9 Arabica grown at 1,350m in the Bababudangiri hills of Chikmagalur, "
			"roasted medium-light in Bengaluru for notes of dark jaggery, toasted hazelnut, and sweet orange.</p>"
			"<ul><li>Single-option weight tiers with per-variant pricing</li>"
			"<li>Roasted to order every Tuesday &amp; Friday</li>"
			"<li>5% GST specialty coffee slab</li></ul>"
		),
		"hsn": "09012110",
		"gst_rate": 5,
		"options": [
			{"attribute": "Size", "values": ["250g", "500g", "1kg"]},
		],
		"price": 599,
		"sale_price": None,
		"wholesale_price": 399,
		"size_prices": {
			"250g": (599, None, 399),
			"500g": (1099, 999, 729),
			"1kg": (1999, 1799, 1349),
		},
		"images": {
			"Default": [f"{IMG_ROOT}/coffee-chikmagalur.webp"],
		},
		"stock": 60,
	},
	{
		"title": "First-Flush Darjeeling Loose Leaf Tea",
		"category": "Pantry & Brew",
		"description": (
			"<p>Spring-harvest whole leaf FTGFOP1 tea from a high-elevation heritage garden in Kurseong. "
			"Packed inside a reusable double-lidded brushed brass caddy for lasting floral aroma.</p>"
			"<ul><li>Tasting notes: white peach, muscatel, wild spring jasmine</li>"
			"<li>Steep 2.5g at 85°C for 3 minutes</li></ul>"
		),
		"hsn": "09024020",
		"gst_rate": 5,
		"options": [
			{"attribute": "Size", "values": ["100g", "250g"]},
		],
		"price": 649,
		"sale_price": None,
		"wholesale_price": 429,
		"size_prices": {
			"100g": (649, None, 429),
			"250g": (1399, 1249, 899),
		},
		"images": {
			"Default": [f"{IMG_ROOT}/tea-darjeeling.webp"],
		},
		"stock": 40,
	},
	{
		"title": "Mysore Sandalwood & Vetiver Body Oil",
		"category": "Bath & Botanicals",
		"description": (
			"<p>Fast-absorbing cold-pressed sweet almond and sesame base infused with steam-distilled "
			"Mysore sandalwood heartwood and wild North Indian khus vetiver root.</p>"
			"<ul><li>UV-protective amber apothecary glass with calibrated dropper</li>"
			"<li>100% botanical, zero synthetic fragrance or mineral oil</li>"
			"<li>18% GST personal care slab</li></ul>"
		),
		"hsn": "33049990",
		"gst_rate": 18,
		"options": [
			{"attribute": "Size", "values": ["100ml", "200ml"]},
		],
		"price": 1199,
		"sale_price": None,
		"wholesale_price": 779,
		"size_prices": {
			"100ml": (1199, None, 779),
			"200ml": (2099, 1899, 1349),
		},
		"images": {
			"Default": [f"{IMG_ROOT}/body-oil-sandalwood.webp"],
		},
		"stock": 32,
	},
	{
		"title": "Hand-Hammered Brass Espresso Tamper",
		"category": "Home & Tableware",
		"description": (
			"<p>Solid lathe-turned and hand-planished 58.5mm espresso tamper paired with a matching "
			"forged oval catch tray, crafted by fifth-generation metalworkers in Moradabad.</p>"
			"<ul><li>Simple single-SKU product (no variants)</li>"
			"<li>Weighted 480g ergonomic handle with unlacquered living brass finish</li></ul>"
		),
		"hsn": "69120010",
		"gst_rate": 12,
		"options": [],
		"price": 1899,
		"sale_price": 1599,
		"wholesale_price": 1149,
		"images": {
			"Default": [f"{IMG_ROOT}/brass-tamper-tray.webp"],
		},
		"stock": 19,
	},
)

SEEDED_REVIEWS = (
	("Handloom Linen Overshirt", "Ananya Rao", 5, "Breathes like a dream in Bengaluru weather",
	 "The weight of the slub linen feels substantial without ever feeling warm. Washed it twice and the drape only got better."),
	("Handloom Linen Overshirt", "Rohan Deshmukh", 5, "Proper corozo buttons & sharp stitching",
	 "Wore the Indigo overshirt straight off a flight to Goa. Easily holds its own against shirts twice the price."),
	("Full-Grain Leather Studio Tote", "Meera Nair", 5, "Fits my 16-inch MacBook and charger cleanly",
	 "Zero synthetic lining to peel — just thick vegetable-tanned leather that already shows a warm amber patina."),
	("Studio Stoneware Pour-Over Set", "Kabir Malhotra", 5, "Holds heat far better than glass drippers",
	 "Ordered the 600ml Speckled Cream set for our studio pantry. Pours cleanly without dripping."),
	("Chikmagalur Single-Estate Coffee", "Devika Iyer", 5, "Clean jaggery sweetness on V60",
	 "Roasted three days before delivery. The 500g pack hits the sweet spot for our weekday morning brews."),
	("Mysore Sandalwood & Vetiver Body Oil", "Nandini Kulkarni", 5, "Grounded, earthy scent that lingers softly",
	 "Absorbs right after a shower without feeling greasy. Love the heavy amber glass dropper bottle."),
	("Hand-Hammered Brass Espresso Tamper", "Vikramaditya Sen", 5, "Real heirloom heft on the espresso bar",
	 "The 58.5mm base fits my IMS basket snugly and the catch tray keeps grounds off the counter."),
	("Hand-Loomed Waffle Throw Blanket", "Priya Subramanian", 4, "Generous weave and rich rust hue",
	 "Soft right out of the parcel. Slightly heavier than expected, which makes it ideal for AC rooms."),
)

INFO_PAGES = (
	{
		"title": "About Kora & Loom",
		"route": "about",
		"content": (
			"<h2>Slow craft, built for modern daily use</h2>"
			"<p>Kora &amp; Loom is a fictional flagship demo brand built on <strong>Commera</strong> to showcase "
			"real-world Indian D2C and B2B commerce — from pit-loomed textiles and studio ceramics to GST-compliant "
			"invoicing and wholesale quote workflows.</p>"
			"<p>Our Bengaluru flagship studio on 100 Feet Road, Indiranagar also serves as a live Store Pickup point "
			"you can select right at checkout.</p>"
		),
	},
	{
		"title": "Shipping & Returns",
		"route": "shipping-and-returns",
		"content": (
			"<h2>Dispatch &amp; Delivery across India</h2>"
			"<p>Orders above ₹1,999 ship free across India via tracked courier. Standard shipping is ₹99 "
			"(3-5 business days) and Express Air is ₹249 (1-2 business days). Local shoppers in Bengaluru "
			"can also choose complimentary Store Pickup from Indiranagar.</p>"
			"<h3>Easy 14-day returns</h3>"
			"<p>Unworn apparel and unused home objects can be returned within 14 days directly from your Account page.</p>"
		),
	},
	{
		"title": "Wholesale & Hospitality",
		"route": "wholesale-program",
		"content": (
			"<h2>Partner with Kora &amp; Loom</h2>"
			"<p>Boutiques, design studios, cafés, and hospitality groups across India order Kora &amp; Loom "
			"with dedicated Wholesale Price List pricing, GST tax invoices with buyer GSTIN capture, "
			"Purchase Order references, and custom negotiated quotes.</p>"
			"<p>Try the approved wholesale buyer experience instantly using the <strong>Wholesale</strong> toggle "
			"in the floating demo bar below, or submit a live application on the "
			"<a href='/b2b/apply'>Wholesale Application page</a>.</p>"
		),
	},
)
