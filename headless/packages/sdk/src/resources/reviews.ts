import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	ProductReviewsPage,
	ReviewsListParams,
	SubmitReviewInput,
	UpdateReviewInput,
} from "../types/catalog.js";

export interface ReviewsResource {
	get_list(
		variant: string,
		params?: ReviewsListParams,
		context?: RequestContext,
	): Promise<ProductReviewsPage>;
	submit(input: SubmitReviewInput, context?: RequestContext): Promise<string>;
	update(input: UpdateReviewInput, context?: RequestContext): Promise<ProductReviewsPage>;
}

export function create_reviews_resource(transport: CommeraTransport): ReviewsResource {
	return {
		get_list(variant, params, context) {
			return transport.get<ProductReviewsPage>(
				"reviews.get_reviews",
				{
					variant,
					start: params?.start,
					page_length: params?.page_length,
				},
				context,
			);
		},
		submit(input, context) {
			return transport.post<string>(
				"reviews.submit_review",
				{
					variant: input.variant,
					rating: input.rating,
					review_title: input.review_title,
					comment: input.comment,
				},
				context,
			);
		},
		update(input, context) {
			return transport.post<ProductReviewsPage>(
				"reviews.update_review",
				{
					name: input.name,
					rating: input.rating,
					review_title: input.review_title,
					comment: input.comment,
				},
				context,
			);
		},
	};
}
