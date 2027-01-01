import { is_commera_error } from "@commera/sdk";
import type { APIRoute } from "astro";

import { get_shopper_context, parse_cart_qty } from "../../lib/commera.js";

const SESSION_RETRY_MESSAGE = "Your session could not be refreshed. Please try again.";

function wants_json(request: Request): boolean {
	const accept = request.headers.get("accept") ?? "";
	const content_type = request.headers.get("content-type") ?? "";
	return accept.includes("application/json") || content_type.includes("application/json");
}

function session_unavailable_response(as_json: boolean): Response {
	if (as_json) {
		return Response.json(
			{ error: SESSION_RETRY_MESSAGE },
			{ status: 503, headers: { "Retry-After": "5" } },
		);
	}
	return new Response(SESSION_RETRY_MESSAGE, {
		status: 503,
		headers: { "Retry-After": "5", "Content-Type": "text/plain; charset=utf-8" },
	});
}

async function read_input(request: Request): Promise<Record<string, unknown>> {
	const content_type = request.headers.get("content-type") ?? "";
	if (content_type.includes("application/json")) {
		const json = await request.json().catch(() => ({}));
		if (json && typeof json === "object" && !Array.isArray(json)) {
			return json as Record<string, unknown>;
		}
		return {};
	}
	const form = await request.formData();
	const out: Record<string, unknown> = {};
	for (const [key, value] of form.entries()) {
		if (typeof value === "string") {
			out[key] = value;
		}
	}
	return out;
}

function read_string(input: Record<string, unknown>, key: string): string | undefined {
	const value = input[key];
	return typeof value === "string" ? value.trim() : undefined;
}

export const GET: APIRoute = async ({ cookies, request, clientAddress }) => {
	const ctx = await get_shopper_context(cookies, request, { client_address: clientAddress });
	if (ctx.session_refresh_failed) {
		return session_unavailable_response(true);
	}
	const cart = await ctx.client.cart.get();
	return Response.json({ cart });
};

export const POST: APIRoute = async ({ cookies, request, redirect, clientAddress }) => {
	const input = await read_input(request);
	const action = read_string(input, "action") ?? "add";
	const ctx = await get_shopper_context(cookies, request, {
		create_cart_token: true,
		client_address: clientAddress,
	});
	if (ctx.session_refresh_failed) {
		return session_unavailable_response(wants_json(request));
	}
	const commera = ctx.client;

	try {
		let cart = null;
		switch (action) {
			case "add": {
				const item_code = read_string(input, "item_code");
				const qty =
					"qty" in input ? parse_cart_qty(input.qty, { allow_zero: false }) : 1;
				if (!item_code) {
					return Response.json({ error: "item_code is required." }, { status: 400 });
				}
				if (qty === null) {
					return Response.json({ error: "qty must be a positive integer." }, { status: 400 });
				}
				cart = await commera.cart.add_lines([{ item_code, qty }]);
				break;
			}
			case "update": {
				const line_id = read_string(input, "line_id");
				const qty = parse_cart_qty(input.qty, { allow_zero: true });
				if (!line_id) {
					return Response.json({ error: "line_id is required." }, { status: 400 });
				}
				if (qty === null) {
					return Response.json(
						{ error: "qty must be a non-negative integer." },
						{ status: 400 },
					);
				}
				cart = await commera.cart.update_lines([{ line_id, qty }]);
				break;
			}
			case "remove": {
				const line_id = read_string(input, "line_id");
				if (!line_id) {
					return Response.json({ error: "line_id is required." }, { status: 400 });
				}
				cart = await commera.cart.remove_lines([line_id]);
				break;
			}
			case "apply_code": {
				const code = read_string(input, "code");
				if (!code) {
					return Response.json({ error: "code is required." }, { status: 400 });
				}
				cart = await commera.cart.apply_code(code);
				break;
			}
			case "remove_discount": {
				const code = read_string(input, "code");
				if (!code) {
					return Response.json({ error: "code is required." }, { status: 400 });
				}
				cart = await commera.cart.remove_discount_code(code);
				break;
			}
			default:
				return Response.json({ error: `Unsupported cart action: ${action}` }, { status: 400 });
		}

		if (wants_json(request)) {
			return Response.json({ cart });
		}
		return redirect("/cart", 303);
	} catch (error) {
		const message = is_commera_error(error) ? error.message : "Could not update cart.";
		const status = is_commera_error(error) && error.status >= 400 ? error.status : 500;
		if (wants_json(request)) {
			return Response.json({ error: message }, { status });
		}
		return redirect(`/cart?error=${encodeURIComponent(message)}`, 303);
	}
};
