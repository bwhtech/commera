export interface CommeraErrorOptions {
	status: number;
	exc_type?: string | undefined;
	retry_after?: number | undefined;
	cause?: unknown;
}

export class CommeraError extends Error {
	readonly status: number;
	readonly exc_type: string | undefined;
	readonly retry_after: number | undefined;

	constructor(message: string, options: CommeraErrorOptions) {
		super(message, options.cause !== undefined ? { cause: options.cause } : undefined);
		this.name = "CommeraError";
		this.status = options.status;
		this.exc_type = options.exc_type;
		this.retry_after = options.retry_after;
	}
}

export function is_commera_error(error: unknown): error is CommeraError {
	return error instanceof CommeraError;
}

export function is_not_found(error: unknown): boolean {
	return is_commera_error(error) && (error.status === 404 || error.exc_type === "DoesNotExistError");
}

export function is_unauthorized(error: unknown): boolean {
	return is_commera_error(error) && error.status === 401;
}

export function is_forbidden(error: unknown): boolean {
	return is_commera_error(error) && (error.status === 403 || error.exc_type === "PermissionError");
}

export function is_rate_limited(error: unknown): boolean {
	return is_commera_error(error) && error.status === 429;
}

export function is_cart_changed(error: unknown): boolean {
	return is_commera_error(error) && error.exc_type === "CartChangedError";
}

export function is_checkout_price_changed(error: unknown): boolean {
	return is_commera_error(error) && error.exc_type === "CheckoutPriceChangedError";
}
