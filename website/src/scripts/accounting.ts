const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

function initSwitcher(root: HTMLElement) {
	const bar = root.querySelector<HTMLElement>('.acc-switch');
	const pill = root.querySelector<HTMLElement>('.acc-pill');
	const tabs = Array.from(root.querySelectorAll<HTMLButtonElement>('[data-acc-tab]'));
	const panels = Array.from(root.querySelectorAll<HTMLElement>('[data-acc-panel]'));
	if (!bar || !pill || tabs.length === 0) return;

	const ids = tabs.map((tab) => tab.dataset.accTab ?? '');

	function placePill(target: HTMLButtonElement, immediate: boolean) {
		if (immediate || reducedMotion.matches) pill!.dataset.instant = '';
		pill!.style.width = `${target.offsetWidth}px`;
		pill!.style.height = `${target.offsetHeight}px`;
		pill!.style.transform = `translate3d(${target.offsetLeft}px, ${target.offsetTop}px, 0)`;
		if (immediate || reducedMotion.matches) {
			void pill!.offsetWidth;
			delete pill!.dataset.instant;
		}
	}

	function activate(id: string, immediate = false) {
		const nextIndex = ids.indexOf(id);
		if (nextIndex === -1) return;
		root.dataset.active = id;

		tabs.forEach((tab, index) => {
			tab.setAttribute('aria-pressed', String(index === nextIndex));
		});

		panels.forEach((panel, index) => {
			const active = index === nextIndex;
			panel.dataset.pos = index < nextIndex ? 'before' : index > nextIndex ? 'after' : 'active';
			panel.setAttribute('aria-hidden', String(!active));
			panel.inert = !active;
		});

		placePill(tabs[nextIndex], immediate);
	}

	tabs.forEach((tab) => {
		tab.addEventListener('click', () => {
			const target = tab.dataset.accTab;
			if (!target || root.dataset.active === target) return;
			activate(target, false);
		});
	});

	const syncPill = () => {
		const current = tabs.find((tab) => tab.dataset.accTab === root.dataset.active) ?? tabs[0];
		placePill(current, true);
	};

	const observer = new ResizeObserver(syncPill);
	observer.observe(bar);
	tabs.forEach((tab) => observer.observe(tab));

	activate(root.dataset.active || ids[0], true);
	bar.dataset.pillReady = '';
	document.fonts?.ready.then(syncPill);

	// Pre-warm sibling tab images as the section approaches so tab switches never wait on decode.
	if ('IntersectionObserver' in window) {
		const warmup = new IntersectionObserver(
			(entries) => {
				if (!entries.some((entry) => entry.isIntersecting)) return;
				root.querySelectorAll<HTMLImageElement>('img[loading="lazy"]').forEach((img) => {
					img.loading = 'eager';
				});
				warmup.disconnect();
			},
			{ rootMargin: '420px 0px' },
		);
		warmup.observe(root);
	}
}

document.querySelectorAll<HTMLElement>('[data-acc-switcher]').forEach(initSwitcher);
