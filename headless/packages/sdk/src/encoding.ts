export function bytes_to_base64(bytes: Uint8Array): string {
	let binary = "";
	for (const byte of bytes) {
		binary += String.fromCharCode(byte);
	}
	return btoa(binary);
}

export function base64_to_bytes(value: string): Uint8Array | null {
	try {
		const binary = atob(value);
		const bytes = new Uint8Array(binary.length);
		for (let index = 0; index < binary.length; index++) {
			bytes[index] = binary.charCodeAt(index);
		}
		return bytes;
	} catch {
		return null;
	}
}

export function bytes_to_base64url(bytes: Uint8Array): string {
	return bytes_to_base64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

export function random_base64url(byte_length: number): string {
	const bytes = new Uint8Array(byte_length);
	globalThis.crypto.getRandomValues(bytes);
	return bytes_to_base64url(bytes);
}
