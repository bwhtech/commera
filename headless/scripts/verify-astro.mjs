import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { createServer as createNetServer } from "node:net";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const headless_root = resolve(here, "..");
const starter_root = join(headless_root, "starters", "astro");
const starter_start = join(starter_root, "scripts", "start.mjs");
const starter_env_path = join(starter_root, ".env");

async function find_free_port() {
	return new Promise((resolve_port, reject_port) => {
		const srv = createNetServer();
		srv.once("error", reject_port);
		srv.listen(0, "127.0.0.1", () => {
			const addr = srv.address();
			const port = typeof addr === "object" && addr ? addr.port : 0;
			srv.close(() => resolve_port(port));
		});
	});
}

async function seal_session_cookie(payload, secret) {
	const material = new TextEncoder().encode(`commera-astro:session:${secret}`);
	const digest = await globalThis.crypto.subtle.digest("SHA-256", material);
	const key = await globalThis.crypto.subtle.importKey("raw", digest, { name: "AES-GCM" }, false, [
		"encrypt",
	]);
	const iv = globalThis.crypto.getRandomValues(new Uint8Array(12));
	const encrypted = new Uint8Array(
		await globalThis.crypto.subtle.encrypt(
			{ name: "AES-GCM", iv },
			key,
			new TextEncoder().encode(JSON.stringify(payload)),
		),
	);
	return `${Buffer.from(iv).toString("base64url")}.${Buffer.from(encrypted).toString("base64url")}`;
}

async function start_stub_upstream() {
	const received = [];
	let oauth_status = 503;
	const server = createServer((req, res) => {
		received.push({ method: req.method ?? "GET", url: req.url ?? "", headers: req.headers });
		if (req.url?.includes("frappe.integrations.oauth2.get_token")) {
			res.writeHead(oauth_status, { "Content-Type": "application/json" });
			res.end(JSON.stringify({ error: "temporarily_unavailable" }));
			return;
		}
		res.writeHead(200, { "Content-Type": "application/json" });
		res.end(JSON.stringify({ data: null }));
	});
	await new Promise((resolve_listen) => server.listen(0, "127.0.0.1", resolve_listen));
	const addr = server.address();
	return {
		server,
		port: addr.port,
		received,
		set_oauth_status: (code) => {
			oauth_status = code;
		},
	};
}

async function wait_for_health(port) {
	for (let attempt = 0; attempt < 40; attempt++) {
		try {
			const res = await fetch(`http://127.0.0.1:${port}/api/health`);
			if (res.ok) {
				return;
			}
		} catch {
			/* server starting */
		}
		await new Promise((r) => setTimeout(r, 200));
	}
	throw new Error(`Astro server on port ${port} did not become ready.`);
}

async function spawn_starter(port, env) {
	const child = spawn(process.execPath, [starter_start], {
		env: { ...env, HOST: "127.0.0.1", PORT: String(port) },
		stdio: "pipe",
	});
	await wait_for_health(port);
	return child;
}

async function main() {
	const had_env = existsSync(starter_env_path);
	const saved_env = had_env ? readFileSync(starter_env_path, "utf8") : null;
	const clean_build_env = { ...process.env };
	delete clean_build_env.COMMERA_SITE_URL;

	const upstream = await start_stub_upstream();
	const session_secret = "verify_astro_session_secret_012345";
	let astro_untrusted = null;
	let astro_trusted = null;

	try {
		// 1. Build via Turbo with COMMERA_SITE_URL ONLY in .env, then change .env to confirm cache busting.
		writeFileSync(starter_env_path, "COMMERA_SITE_URL=https://initial.example.com\n");
		execFileSync("pnpm", ["exec", "turbo", "run", "build", "--filter=@commera/astro-starter"], {
			cwd: headless_root,
			env: clean_build_env,
			stdio: "inherit",
		});

		writeFileSync(
			starter_env_path,
			[
				`COMMERA_URL=http://127.0.0.1:${upstream.port}`,
				`COMMERA_PUBLIC_URL=http://127.0.0.1:${upstream.port}`,
				"COMMERA_SITE_URL=https://dotenv.example.com",
				"COMMERA_OAUTH_CLIENT_ID=test_client",
				"COMMERA_OAUTH_CLIENT_SECRET=test_secret",
				`COMMERA_SESSION_SECRET=${session_secret}`,
			].join("\n") + "\n",
		);
		execFileSync("pnpm", ["exec", "turbo", "run", "build", "--filter=@commera/astro-starter"], {
			cwd: headless_root,
			env: clean_build_env,
			stdio: "inherit",
		});

		const untrusted_port = await find_free_port();
		const untrusted_env = { ...clean_build_env };
		delete untrusted_env.COMMERA_URL;
		delete untrusted_env.COMMERA_PUBLIC_URL;
		delete untrusted_env.COMMERA_TRUST_PROXY;
		astro_untrusted = await spawn_starter(untrusted_port, untrusted_env);

		// 2. Spoofed X-Forwarded-For must NOT reach upstream when COMMERA_TRUST_PROXY is unset.
		const spoof_res = await fetch(`http://127.0.0.1:${untrusted_port}/api/cart`, {
			headers: { "X-Forwarded-For": "6.6.6.6, 10.0.0.1" },
		});
		assert.equal(spoof_res.status, 200);
		assert.equal(upstream.received.at(-1)?.headers["x-forwarded-for"], undefined);
		console.log("  ✓ Built Astro server drops spoofed X-Forwarded-For when COMMERA_TRUST_PROXY is unset");

		// 3. .env-only production COMMERA_SITE_URL allows same-origin forms and blocks cross-origin (403).
		const prod_form_res = await fetch(`http://127.0.0.1:${untrusted_port}/api/cart`, {
			method: "POST",
			headers: {
				"Content-Type": "application/x-www-form-urlencoded",
				"X-Forwarded-Proto": "https",
				"X-Forwarded-Host": "dotenv.example.com",
				Origin: "https://dotenv.example.com",
				Accept: "application/json",
			},
			body: "action=add&item_code=SKU-1&qty=1",
		});
		assert.equal(prod_form_res.status, 200, `same-origin .env form POST got ${prod_form_res.status}`);

		const evil_form_res = await fetch(`http://127.0.0.1:${untrusted_port}/api/cart`, {
			method: "POST",
			headers: {
				"Content-Type": "application/x-www-form-urlencoded",
				"X-Forwarded-Proto": "https",
				"X-Forwarded-Host": "dotenv.example.com",
				Origin: "https://evil.example",
			},
			body: "action=add&item_code=SKU-1&qty=1",
		});
		assert.equal(evil_form_res.status, 403, "cross-origin form POST must return 403");
		console.log("  ✓ .env-only COMMERA_SITE_URL Turbo build invalidates cache and enforces CSRF origins");

		// 4. Blank and malformed quantities must return 400 without removing cart lines upstream.
		const count_before_bad_qty = upstream.received.length;
		for (const bad_qty of ["", "abc", "-2", "1.5"]) {
			const res = await fetch(`http://127.0.0.1:${untrusted_port}/api/cart`, {
				method: "POST",
				headers: {
					"Content-Type": "application/x-www-form-urlencoded",
					"X-Forwarded-Proto": "https",
					"X-Forwarded-Host": "dotenv.example.com",
					Origin: "https://dotenv.example.com",
					Accept: "application/json",
				},
				body: `action=update&line_id=LINE-1&qty=${encodeURIComponent(bad_qty)}`,
			});
			assert.equal(res.status, 400, `expected 400 for malformed qty=${JSON.stringify(bad_qty)}`);
		}
		assert.equal(upstream.received.length, count_before_bad_qty, "malformed qty reached upstream");
		console.log("  ✓ Blank and malformed cart quantities rejected (400) without touching upstream");

		// 5. Transient OAuth refresh failures (429/503) return 503 and never fall back to a guest cart.
		const expired_cookie = await seal_session_cookie(
			{
				access_token: "expired_tok",
				refresh_token: "rt_retry_check",
				token_type: "Bearer",
				expires_at: Date.now() - 60_000,
			},
			session_secret,
		);
		for (const code of [429, 503]) {
			upstream.set_oauth_status(code);
			const cart_calls_before = upstream.received.filter((r) => r.url.includes("cart.")).length;
			const retry_res = await fetch(`http://127.0.0.1:${untrusted_port}/api/cart`, {
				method: "POST",
				headers: {
					"Content-Type": "application/x-www-form-urlencoded",
					"X-Forwarded-Proto": "https",
					"X-Forwarded-Host": "dotenv.example.com",
					Origin: "https://dotenv.example.com",
					Accept: "application/json",
					Cookie: `commera_session=${expired_cookie}`,
				},
				body: "action=add&item_code=SKU-1&qty=1",
			});
			assert.equal(retry_res.status, 503, `expected 503 on transient OAuth ${code}`);
			assert.ok(retry_res.headers.get("retry-after"), "expected Retry-After header");
			const set_cookies = retry_res.headers.getSetCookie?.() ?? [];
			assert.ok(
				!set_cookies.some((cookie) => cookie.startsWith("commera_session=")),
				"must not clear or overwrite session cookie",
			);
			assert.ok(
				!set_cookies.some((cookie) => cookie.startsWith("commera_cart_token=")),
				"must not mint guest cart token",
			);
			const cart_calls_after = upstream.received.filter((r) => r.url.includes("cart.")).length;
			assert.equal(cart_calls_after, cart_calls_before, "cart mutation executed after refresh failure");
		}
		console.log("  ✓ Transient OAuth 429/503 refresh failures return 503 without guest cart fallback");

		// 6. Positive control: trusted proxy mode forwards the rightmost trusted hop to upstream.
		const trusted_port = await find_free_port();
		astro_trusted = await spawn_starter(trusted_port, {
			...untrusted_env,
			COMMERA_TRUST_PROXY: "true",
			COMMERA_TRUST_PROXY_HOPS: "1",
		});
		const trusted_res = await fetch(`http://127.0.0.1:${trusted_port}/api/cart`, {
			headers: { "X-Forwarded-For": "6.6.6.6, 203.0.113.55" },
		});
		assert.equal(trusted_res.status, 200);
		assert.equal(upstream.received.at(-1)?.headers["x-forwarded-for"], "203.0.113.55");
		console.log("  ✓ Positive control: COMMERA_TRUST_PROXY=true forwards trusted hop 203.0.113.55");
	} finally {
		astro_untrusted?.kill();
		astro_trusted?.kill();
		upstream.server.close();
		if (had_env && saved_env !== null) {
			writeFileSync(starter_env_path, saved_env);
		} else if (existsSync(starter_env_path)) {
			rmSync(starter_env_path);
		}
	}
}

await main();
