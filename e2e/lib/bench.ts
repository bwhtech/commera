import { execFileSync } from 'node:child_process';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { BENCH, SITE } from './env';

export function bench<T = unknown>(
	helper: string,
	kwargs: Record<string, unknown> = {},
): T | null {
	const frappeArgs = [
		'--site',
		SITE,
		'execute',
		`commera.tests.e2e_support.${helper}`,
		'--kwargs',
		JSON.stringify(kwargs),
	];
	// Invoke the bench virtualenv directly when present so both Pilot and classic benches work.
	const venvPython = path.join(BENCH, 'env', 'bin', 'python');
	const useVenv = existsSync(venvPython);
	const command = useVenv ? venvPython : 'bench';
	const args = useVenv
		? ['-m', 'frappe.utils.bench_helper', 'frappe', ...frappeArgs]
		: frappeArgs;
	const cwd = useVenv ? path.join(BENCH, 'sites') : BENCH;
	let output: string;
	try {
		output = execFileSync(command, args, {
			cwd,
			encoding: 'utf8',
			stdio: ['ignore', 'pipe', 'pipe'],
		});
	} catch (error) {
		const { stdout = '', stderr = '' } = error as {
			stdout?: string;
			stderr?: string;
		};
		const lines = `${stdout}\n${stderr}`.trim().split('\n');
		const cause = lines.find((line) => /^[\w.]+(Error|Exception): /.test(line));
		throw new Error(
			`bench ${helper} failed: ${cause || lines.slice(-5).join('\n')}`,
		);
	}
	const lastLine = output.trim().split('\n').pop();
	if (!lastLine) return null;
	try {
		return JSON.parse(lastLine) as T;
	} catch {
		return lastLine as T;
	}
}

export function getSignupCode(email: string, purpose?: string) {
	return bench<number>('get_signup_code', { email, purpose });
}

export function markPaymentPaid(referenceId: string) {
	return bench<string>('mark_payment_paid', { reference_id: referenceId });
}
