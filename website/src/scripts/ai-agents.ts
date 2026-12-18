for (const section of document.querySelectorAll('.flow-section')) {
	const list = section.querySelector<HTMLElement>('.flow-tasks')!;
	const tasks = list.querySelectorAll<HTMLButtonElement>('.flow-task button');
	const panels = section.querySelectorAll<HTMLElement>('.flow-panel');
	// Reserve the tallest description even after the font loads or the copy changes.
	const descriptions = [...list.querySelectorAll('p')];
	const observer = new ResizeObserver(() => {
		list.style.setProperty('--detail-height', Math.max(...descriptions.map(p => p.offsetHeight)) + 'px');
	});
	descriptions.forEach(p => observer.observe(p));

	panels.forEach((panel, i) => { panel.inert = i !== 0; });
	tasks.forEach((task, index) => {
		task.addEventListener('click', () => {
			tasks.forEach((button, i) => {
				const active = i === index;
				button.setAttribute('aria-pressed', String(active));
				panels[i].dataset.pos = i < index ? 'before' : i > index ? 'after' : 'active';
				panels[i].setAttribute('aria-hidden', String(!active));
				panels[i].inert = !active;
				if (!active) panels[i].querySelector('video')?.pause();
			});
		});
	});
}

const TYPING_RATE = 2;

for (const film of document.querySelectorAll('.flow-film')) {
	const video = film.querySelector('video')!;
	const button = film.querySelector('button')!;
	const label = button.dataset.title!;
	const typingEnd = Number(video.dataset.typingEnd) || 0;
	let rateFrame = 0;
	button.hidden = false;
	video.controls = false;

	function syncRate() {
		const target = typingEnd > 0 && video.currentTime < typingEnd ? TYPING_RATE : 1;
		if (video.playbackRate !== target) video.playbackRate = target;
	}
	function stopRateSync() {
		cancelAnimationFrame(rateFrame);
		rateFrame = 0;
	}
	function watchRate() {
		syncRate();
		if (video.paused || video.ended || !typingEnd || video.currentTime >= typingEnd) {
			rateFrame = 0;
			return;
		}
		rateFrame = requestAnimationFrame(watchRate);
	}
	function updatePlayback() {
		const action = video.ended ? 'Replay' : video.paused ? 'Play demo' : 'Pause';
		button.querySelector('span')!.textContent = action;
		button.setAttribute('aria-label', action + ': ' + label);
		button.classList.toggle('playing', !video.paused);
		if (video.paused || video.ended) stopRateSync();
		else watchRate();
	}
	for (const event of ['play', 'pause', 'ended']) video.addEventListener(event, updatePlayback);
	video.addEventListener('seeked', syncRate);
	const toggle = () => {
		if (!video.paused) return video.pause();
		if (video.ended) video.currentTime = 0;
		syncRate();
		video.play().catch((error) => {
			if (error.name === 'AbortError') return;
			video.controls = true;
			button.hidden = true;
		});
	};
	button.addEventListener('click', toggle);
	video.addEventListener('click', () => {
		if (!video.controls) toggle();
	});
}

const chatSwitch = document.querySelector<HTMLElement>('.chat-switch');
const topics = document.querySelectorAll<HTMLButtonElement>('.chat-switch button');
const replies = document.querySelectorAll<HTMLElement>('.chat-reply');
replies.forEach((reply, i) => { reply.inert = i !== 0; });
topics.forEach((topic, index) => {
	topic.addEventListener('click', () => {
		if (chatSwitch) chatSwitch.dataset.active = String(index);
		topics.forEach((button, i) => {
			const active = i === index;
			button.setAttribute('aria-pressed', String(active));
			replies[i].dataset.pos = i < index ? 'before' : i > index ? 'after' : 'active';
			replies[i].setAttribute('aria-hidden', String(!active));
			replies[i].inert = !active;
		});
	});
});

const guide = document.querySelector<HTMLDetailsElement>('#connect')!;
function showGuide() {
	if (location.hash === '#connect') guide.open = true;
}
showGuide();
window.addEventListener('hashchange', showGuide);
document.querySelector('.faq a[href="#connect"]')?.addEventListener('click', () => {
	guide.open = true;
});

const order = document.querySelector<HTMLButtonElement>('.try-order')!;
const orderLabel = order.querySelector('span')!;
const steps = document.querySelectorAll<HTMLElement>('.shop-reply p');
const back = document.querySelector<HTMLButtonElement>('.back-order')!;
const actions = ['Review order', 'Place order', 'Try again'];
let step = 0;
function showStep(next: number) {
	step = next;
	steps.forEach((message, index) => { message.hidden = step !== index; });
	back.hidden = step !== 1;
	orderLabel.textContent = actions[step];
}
order.addEventListener('click', () => showStep((step + 1) % steps.length));
back.addEventListener('click', () => {
	showStep(0);
	order.focus();
});
