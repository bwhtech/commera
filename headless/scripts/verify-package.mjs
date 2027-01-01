import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const headless_root = resolve(here, "..");
const sdk_dir = join(headless_root, "packages", "sdk");
const tsc_bin = join(headless_root, "node_modules", ".bin", "tsc");
const node_types_dir = join(sdk_dir, "node_modules", "@types");

const temp_dir = mkdtempSync(join(tmpdir(), "commera-sdk-consumer-"));

try {
	// Pack the real npm tarball and install its contents into an isolated consumer directory.
	const pack_out = execFileSync("pnpm", ["pack", "--pack-destination", temp_dir], {
		cwd: sdk_dir,
		encoding: "utf8",
	});
	const tgz_line = pack_out
		.trim()
		.split(/\r?\n/)
		.find((line) => line.endsWith(".tgz"));
	assert.ok(tgz_line, `Expected tarball path from pnpm pack, got:\n${pack_out}`);

	const consumer_pkg_dir = join(temp_dir, "node_modules", "@commera", "sdk");
	mkdirSync(consumer_pkg_dir, { recursive: true });
	execFileSync("tar", ["-xzf", tgz_line, "--strip-components=1", "-C", consumer_pkg_dir]);
	cpSync(node_types_dir, join(temp_dir, "node_modules", "@types"), { recursive: true });

	writeFileSync(
		join(temp_dir, "package.json"),
		JSON.stringify({ name: "node-only-consumer", private: true, type: "module" }, null, 2),
	);
	writeFileSync(
		join(temp_dir, "tsconfig.json"),
		JSON.stringify(
			{
				compilerOptions: {
					target: "ES2023",
					lib: ["ES2023"],
					types: ["node"],
					module: "NodeNext",
					moduleResolution: "NodeNext",
					strict: true,
					exactOptionalPropertyTypes: true,
					noUncheckedIndexedAccess: true,
					skipLibCheck: false,
					noEmit: true,
				},
				include: ["consumer.ts"],
			},
			null,
			2,
		),
	);
	writeFileSync(
		join(temp_dir, "consumer.ts"),
		[
			'import { create_commera, generate_cart_token, is_not_found, type CommeraClient } from "@commera/sdk";',
			'import { create_pkce_pair, exchange_code, get_sign_in_url } from "@commera/sdk/oauth";',
			'import { get_invalidation_targets, is_known_webhook_event, parse_webhook_request, sign_webhook_body } from "@commera/sdk/webhooks";',
			"",
			"export const client: CommeraClient = create_commera({",
			'	base_url: "https://store.example.com",',
			'	headers: { "X-Storefront": "node-only" },',
			"});",
			"export const helpers = {",
			"	generate_cart_token,",
			"	is_not_found,",
			"	create_pkce_pair,",
			"	exchange_code,",
			"	get_sign_in_url,",
			"	get_invalidation_targets,",
			"	is_known_webhook_event,",
			"	parse_webhook_request,",
			"	sign_webhook_body,",
			"};",
		].join("\n"),
	);

	execFileSync(tsc_bin, ["-p", join(temp_dir, "tsconfig.json")], { stdio: "inherit" });
	console.log("  ✓ Node-only TypeScript consumer compiled (lib: ES2023, types: node, skipLibCheck: false)");

	// Verify both bare-specifier CJS require() and ESM import() via the package exports map.
	const consumer_req = createRequire(join(temp_dir, "index.cjs"));
	const cjs_main = consumer_req("@commera/sdk");
	const cjs_oauth = consumer_req("@commera/sdk/oauth");
	const cjs_webhooks = consumer_req("@commera/sdk/webhooks");
	assert.equal(typeof cjs_main.create_commera, "function");
	assert.equal(typeof cjs_oauth.create_pkce_pair, "function");
	assert.equal(typeof cjs_webhooks.parse_webhook_request, "function");
	console.log("  ✓ CJS require() resolved @commera/sdk, /oauth, and /webhooks");

	writeFileSync(
		join(temp_dir, "esm-smoke.mjs"),
		[
			'import assert from "node:assert/strict";',
			'import { create_commera } from "@commera/sdk";',
			'import { get_sign_in_url } from "@commera/sdk/oauth";',
			'import { verify_webhook_signature } from "@commera/sdk/webhooks";',
			'assert.equal(typeof create_commera, "function");',
			'assert.equal(typeof get_sign_in_url, "function");',
			'assert.equal(typeof verify_webhook_signature, "function");',
		].join("\n"),
	);
	execFileSync(process.execPath, [join(temp_dir, "esm-smoke.mjs")], {
		cwd: temp_dir,
		stdio: "inherit",
	});
	console.log("  ✓ Bare-specifier ESM import() resolved @commera/sdk, /oauth, and /webhooks");
} finally {
	rmSync(temp_dir, { recursive: true, force: true });
}
