export function read_env(name: string): string | undefined {
	const from_process = process.env[name]?.trim();
	if (from_process) {
		return from_process;
	}
	const meta_env = (import.meta as { env?: Record<string, unknown> }).env;
	const from_meta = typeof meta_env?.[name] === "string" ? meta_env[name].trim() : undefined;
	return from_meta || undefined;
}
