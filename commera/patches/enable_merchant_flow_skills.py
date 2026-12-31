from commera.automation.flow_skills import enable_commera_flow_skill


def execute():
	enable_commera_flow_skill(
		"commera/discounts",
		"commera/gift-cards",
		"commera/marketing",
		"commera/markets-languages",
		"commera/orders",
		"commera/products",
		"commera/store-setup",
		"commera/storefront-content",
		"commera/wholesale",
	)
