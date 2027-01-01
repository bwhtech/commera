import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	CaptureCheckoutEmailInput,
	CheckoutResult,
	CheckoutState,
	PaymentMethod,
	PaymentSession,
	PickupLocation,
	SetCheckoutAddressesInput,
	SetStorePickupInput,
	ShippingOptions,
	StartPaymentInput,
} from "../types/checkout.js";

export interface CheckoutResource {
	get(context?: RequestContext): Promise<CheckoutState | null>;
	refresh(context?: RequestContext): Promise<CheckoutState | null>;
	set_addresses(
		input: SetCheckoutAddressesInput,
		context?: RequestContext,
	): Promise<CheckoutState>;
	list_pickup_locations(context?: RequestContext): Promise<PickupLocation[]>;
	set_store_pickup(input: SetStorePickupInput, context?: RequestContext): Promise<CheckoutState>;
	list_shipping_options(context?: RequestContext): Promise<ShippingOptions>;
	set_shipping_option(
		option_id?: string | null,
		context?: RequestContext,
	): Promise<CheckoutState>;
	list_payment_methods(context?: RequestContext): Promise<PaymentMethod[]>;
	start_payment(input: StartPaymentInput, context?: RequestContext): Promise<PaymentSession>;
	complete(reference_id?: string, context?: RequestContext): Promise<CheckoutResult>;
	capture_email(
		input?: CaptureCheckoutEmailInput,
		context?: RequestContext,
	): Promise<{ recorded: boolean }>;
}

export function create_checkout_resource(transport: CommeraTransport): CheckoutResource {
	return {
		get(context) {
			return transport.get<CheckoutState | null>("checkout.get", undefined, context);
		},
		refresh(context) {
			return transport.post<CheckoutState | null>("checkout.refresh", {}, context);
		},
		set_addresses(input, context) {
			return transport.post<CheckoutState>(
				"checkout.set_addresses",
				{
					billing_address: input.billing_address,
					shipping_address: input.shipping_address,
					email: input.email,
					business: input.business,
				},
				context,
			);
		},
		list_pickup_locations(context) {
			return transport.get<PickupLocation[]>("checkout.list_pickup_locations", undefined, context);
		},
		set_store_pickup(input, context) {
			return transport.post<CheckoutState>(
				"checkout.set_store_pickup",
				{
					warehouse: input.warehouse,
					email: input.email,
					business: input.business,
				},
				context,
			);
		},
		list_shipping_options(context) {
			return transport.get<ShippingOptions>("checkout.list_shipping_options", undefined, context);
		},
		set_shipping_option(option_id, context) {
			return transport.post<CheckoutState>(
				"checkout.set_shipping_option",
				{ option_id: option_id ?? null },
				context,
			);
		},
		list_payment_methods(context) {
			return transport.get<PaymentMethod[]>("checkout.list_payment_methods", undefined, context);
		},
		async start_payment(input, context) {
			const session = await transport.post<PaymentSession>(
				"checkout.start_payment",
				{
					payment_method: input.payment_method,
					expected_total: input.expected_total,
					expected_version: input.expected_version,
					payment_phone: input.payment_phone,
				},
				context,
			);
			return {
				...session,
				redirect_url: transport.asset_url(session.redirect_url),
			};
		},
		complete(reference_id, context) {
			return transport.post<CheckoutResult>("checkout.complete", { reference_id }, context);
		},
		capture_email(input, context) {
			return transport.post<{ recorded: boolean }>(
				"abandoned_checkout.capture_checkout_email",
				{
					email: input?.email,
					customer_name: input?.customer_name,
				},
				context,
			);
		},
	};
}
