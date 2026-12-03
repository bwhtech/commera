import read_only_tools from './read_only_tools.json' with { type: 'json' };

// A write that returns store or shopper text still marks it untrusted.
export const RETURNS_STORE_DATA = { untrustedContentHint: true };
export const READS_STORE_DATA = {
	readOnlyHint: true,
	untrustedContentHint: true,
};
export const NO_INPUT = { type: 'object', properties: {} };

export function navigate(path) {
	globalThis.location.assign(path);
	return { navigating_to: path };
}

// The public MCP server at /mcp/public reads the same file.
export function read_only_tool(name) {
	return { name, ...read_only_tools[name] };
}
