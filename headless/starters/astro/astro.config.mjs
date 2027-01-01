import { dirname } from "node:path";
import { fileURLToPath } from "node:url";

import node from "@astrojs/node";
import { defineConfig } from "astro/config";

import { read_dotenv_files } from "./scripts/dotenv.mjs";

const starter_root = dirname(fileURLToPath(import.meta.url));
const dotenv = read_dotenv_files(starter_root);
const site_url = (
	process.env.COMMERA_SITE_URL !== undefined
		? process.env.COMMERA_SITE_URL
		: dotenv.COMMERA_SITE_URL
)?.trim();
const allowed_domains = [{ hostname: "localhost" }, { hostname: "127.0.0.1" }];

if (site_url) {
	const parsed = new URL(site_url);
	allowed_domains.push({
		protocol: parsed.protocol.replace(":", ""),
		hostname: parsed.hostname,
		...(parsed.port ? { port: parsed.port } : {}),
	});
}

export default defineConfig({
	...(site_url ? { site: site_url } : {}),
	output: "server",
	adapter: node({ mode: "standalone" }),
	security: {
		checkOrigin: true,
		allowedDomains: allowed_domains,
	},
});
