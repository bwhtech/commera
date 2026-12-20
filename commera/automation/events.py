"""Commera domain events registered with Frappe's automation_engine."""

AUTOMATION_EVENTS = {
	"commera.checkout_abandoned": {
		"label": "Checkout Abandoned",
		"description": "Fired after a shopper leaves checkout idle with an email address.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": [
			{"label": "This abandoned checkout", "value": "{{ doc.name }}"},
			{"label": "Shopper email", "value": "{{ doc.email }}"},
		],
	},
	"commera.order_placed": {
		"label": "Order Placed",
		"description": "Fired when a storefront order is placed, matching any open abandoned checkout.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": [
			{"label": "This abandoned checkout", "value": "{{ doc.name }}"},
			{"label": "Shopper email", "value": "{{ doc.email }}"},
		],
	},
	"commera.checkout_recovered": {
		"label": "Checkout Recovered",
		"description": "Fired when an abandoned checkout converts into a storefront order.",
		"subject": {"doctype": "Commera Abandoned Checkout", "name_key": "abandoned_checkout"},
		"correlation_options": [
			{"label": "This abandoned checkout", "value": "{{ doc.name }}"},
			{"label": "Shopper email", "value": "{{ doc.email }}"},
		],
	},
}
