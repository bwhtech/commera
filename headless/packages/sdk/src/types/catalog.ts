import type { Rating, Seo, SortKey } from "./common.js";

export interface ProductCard {
	id: string;
	handle: string;
	title: string;
	vendor: string | null;
	product_type: string | null;
	color: string | null;
	image: string | null;
	hover_image: string | null;
	currency: string;
	price: number | null;
	price_varies: boolean;
	compare_at_price: number | null;
	unit: string | null;
	available: boolean;
	is_gift_card: boolean;
	rating: Rating;
	updated_at: string | null;
}

export interface FacetValue {
	value: string;
	count: number;
}

export interface OptionFacet {
	name: string;
	values: FacetValue[];
}

export interface PriceFacet {
	min: number;
	max: number;
	currency: string;
}

export interface ProductFacets {
	brands: FacetValue[];
	colors: FacetValue[];
	sizes: FacetValue[];
	options: OptionFacet[];
	price: PriceFacet;
}

export interface ProductPage {
	products: ProductCard[];
	total: number;
	page: number;
	page_size: number;
	facets: ProductFacets;
}

export interface ProductListParams {
	collection?: string | undefined;
	query?: string | undefined;
	brands?: readonly string[] | string | undefined;
	colors?: readonly string[] | string | undefined;
	sizes?: readonly string[] | string | undefined;
	min_price?: number | undefined;
	max_price?: number | undefined;
	on_sale?: boolean | undefined;
	sort?: SortKey | (string & {}) | undefined;
	page?: number | undefined;
	page_size?: number | undefined;
}

export interface ProductOptionSwatch {
	color?: string | null;
	image?: string | null;
}

export interface ProductOptionValue {
	name?: string;
	value?: string;
	handle?: string;
	selected?: boolean;
	available?: boolean;
	swatch?: ProductOptionSwatch | null;
}

export interface ProductOption {
	name: string;
	values: ProductOptionValue[];
}

export interface SelectedOption {
	name: string;
	value: string;
}

export interface ProductVariant {
	id: string;
	title: string;
	size: string;
	options: SelectedOption[];
	price: number | null;
	compare_at_price: number | null;
	unit: string | null;
	available: boolean;
	quantity_available: number | null;
}

export interface ProductCollectionRef {
	handle: string;
	title: string;
}

export interface Product {
	id: string;
	handle: string;
	title: string;
	vendor: string | null;
	color: string | null;
	description_html: string;
	images: string[];
	collection: ProductCollectionRef | null;
	currency: string;
	price: number | null;
	unit: string | null;
	available: boolean;
	is_gift_card: boolean;
	options: ProductOption[];
	variants: ProductVariant[];
	selected_variant_id: string | null;
	rating: Rating;
	seo: Seo;
	updated_at: string;
}

export interface WishlistPrice {
	handle: string;
	price: number | null;
	compare_at_price: number | null;
	currency?: string;
	available: boolean;
}

export interface Collection {
	handle: string;
	title: string;
	description: string;
	image: string | null;
	seo: Seo;
	updated_at: string;
}

export interface TypeaheadLink {
	title: string;
	url: string;
}

export interface Typeahead {
	query: string;
	corrected_query: string | null;
	products: ProductCard[];
	categories: TypeaheadLink[];
}

export interface CardTypeaheadCategory {
	name: string;
	label: string;
	url: string;
}

export interface CardTypeahead {
	query: string;
	corrected_query: string | null;
	products: Array<Record<string, unknown>>;
	categories: CardTypeaheadCategory[];
}

export interface ProductReview {
	name: string;
	reviewer: string;
	rating: number;
	review_title: string | null;
	comment: string | null;
	verified_purchase: boolean;
	seller_reply: string | null;
	replied_on: string | null;
	replied_by: string | null;
	creation: string;
}

export interface OwnProductReview {
	name: string;
	rating: number;
	review_title: string | null;
	comment: string | null;
	is_published: boolean;
}

export interface ProductReviewsPage {
	reviews: ProductReview[];
	total: number;
	average_rating: number;
	review_count: number;
	histogram: Record<string, number>;
	my_review: OwnProductReview | null;
	has_reviewed: boolean;
	can_review: boolean;
}

export interface ReviewsListParams {
	start?: number | undefined;
	page_length?: number | undefined;
}

export interface SubmitReviewInput {
	variant: string;
	rating: number;
	review_title?: string | undefined;
	comment?: string | undefined;
}

export interface UpdateReviewInput {
	name: string;
	rating: number;
	review_title?: string | undefined;
	comment?: string | undefined;
}
