import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

const DEFAULT_ENV_FILES = [".env", ".env.local", ".env.production", ".env.production.local"];

/** Parse .env files in base_dir into a plain record without mutating process.env. */
export function read_dotenv_files(base_dir, filenames = DEFAULT_ENV_FILES) {
	const parsed = {};
	for (const filename of filenames) {
		const full_path = resolve(base_dir, filename);
		if (!existsSync(full_path)) {
			continue;
		}
		for (const raw_line of readFileSync(full_path, "utf8").split(/\r?\n/)) {
			const line = raw_line.trim();
			if (!line || line.startsWith("#")) {
				continue;
			}
			const cleaned = line.startsWith("export ") ? line.slice(7).trim() : line;
			const eq = cleaned.indexOf("=");
			if (eq <= 0) {
				continue;
			}
			const key = cleaned.slice(0, eq).trim();
			const raw_value = cleaned.slice(eq + 1).trim();
			const quoted = raw_value.match(/^(["'])(.*)\1(?:\s+#.*)?$/);
			const value = quoted ? quoted[2] : raw_value.replace(/\s+#.*$/, "").trim();
			parsed[key] = value;
		}
	}
	return parsed;
}

/** Populate process.env from .env files without overriding already-set variables. */
export function load_dotenv_into_process(base_dir, filenames = DEFAULT_ENV_FILES) {
	const values = read_dotenv_files(base_dir, filenames);
	for (const [key, value] of Object.entries(values)) {
		if (process.env[key] === undefined) {
			process.env[key] = value;
		}
	}
}
