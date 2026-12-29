const grid = document.querySelector('.grid');
const cards = grid.querySelectorAll('.card');
const statusMessage = document.querySelector('.status');

async function enterDemo(card) {
	const { persona, dest } = card.dataset;
	const headers = {
		'Content-Type': 'application/json',
		Accept: 'application/json',
	};
	if (grid.dataset.csrfToken) {
		headers['X-Frappe-CSRF-Token'] = grid.dataset.csrfToken;
	}

	for (const item of cards) item.disabled = true;
	card.setAttribute('aria-busy', 'true');
	statusMessage.textContent = 'Signing in…';
	try {
		const response = await fetch(
			'/api/method/commera.demo.api.switch_persona',
			{
				method: 'POST',
				headers,
				body: JSON.stringify({ persona, redirect_to: dest }),
			},
		);
		const data = await response.json();
		if (!response.ok || !data.message?.redirect_to)
			throw new Error('Sign-in failed');
		window.location.assign(data.message.redirect_to);
	} catch {
		for (const item of cards) item.disabled = false;
		card.removeAttribute('aria-busy');
		card.focus();
		statusMessage.textContent =
			'Could not sign in. Refresh the page and try again.';
	}
}

for (const card of cards) {
	card.addEventListener('click', () => enterDemo(card));
}

// Back can restore a disabled chooser with the previous account's CSRF token.
window.addEventListener('pageshow', (event) => {
	if (event.persisted) window.location.reload();
});

const copyStatus = document.querySelector('.codes p');
for (const button of document.querySelectorAll('.codes button')) {
	button.addEventListener('click', async () => {
		const code = button.querySelector('b');
		try {
			await navigator.clipboard.writeText(code.textContent);
			copyStatus.textContent = `Copied ${code.textContent}.`;
		} catch {
			window.getSelection().selectAllChildren(code);
			copyStatus.textContent = 'Code selected. Use your device’s copy command.';
		}
	});
}
