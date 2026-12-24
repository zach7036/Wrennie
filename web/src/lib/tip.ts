/**
 * What a bar is, said beside it the moment it is pointed at. A chart marks each of its bars with
 * `data-tip` ("3 detections\n8:00 to 8:30 AM": the first line is the figure, the second what it is
 * of) and puts `use:tips` on the box they stand in; one bubble, shared by the whole app, follows
 * the pointer from bar to bar.
 *
 * It is for the eye and the pointer (a finger too: a tap on a bar shows it). What a chart says to a
 * screen reader, and to the keyboard, it says in its own words elsewhere.
 */

let bubble: HTMLDivElement | null = null;
let shownFor: Element | null = null;

function hide() {
	shownFor = null;
	if (bubble) bubble.hidden = true;
}

function show(target: Element) {
	const text = target.getAttribute('data-tip');
	if (!text) return hide();
	if (!bubble) {
		bubble = document.createElement('div');
		bubble.className = 'bar-tip';
		bubble.setAttribute('aria-hidden', 'true');
		document.body.append(bubble);
		// Whatever moves the page under the pointer puts it away.
		window.addEventListener('scroll', hide, { capture: true, passive: true });
		window.addEventListener('blur', hide);
	}
	if (shownFor !== target || bubble.dataset.text !== text) {
		const [first, ...rest] = text.split('\n');
		const strong = document.createElement('strong');
		strong.textContent = first;
		bubble.replaceChildren(strong);
		for (const line of rest) {
			const span = document.createElement('span');
			span.textContent = line;
			bubble.append(span);
		}
		bubble.dataset.text = text;
	}
	shownFor = target;
	bubble.hidden = false;
	const box = target.getBoundingClientRect();
	const own = bubble.getBoundingClientRect();
	const left = Math.max(6, Math.min(window.innerWidth - own.width - 6, box.left + box.width / 2 - own.width / 2));
	// Above the bar; under it where there is no room above.
	const above = box.top - own.height - 8;
	bubble.style.left = `${Math.round(left)}px`;
	bubble.style.top = `${Math.round(above >= 4 ? above : box.bottom + 8)}px`;
}

/** Say an element's `data-tip` beside it, or put the bubble away: for a chart whose bars the
 * arrow keys walk along, so the keyboard is told what the pointer is. */
export function sayTip(target: Element | null | undefined) {
	if (target) show(target);
	else hide();
}

/** Shows the `data-tip` of whatever inside this box the pointer is on. */
export function tips(node: HTMLElement) {
	const over = (e: PointerEvent) => {
		const found = e.target instanceof Element ? e.target.closest('[data-tip]') : null;
		if (found && node.contains(found)) show(found);
		else hide();
	};
	const leave = () => hide();
	node.addEventListener('pointerover', over);
	node.addEventListener('pointerdown', over);
	node.addEventListener('pointerleave', leave);
	node.addEventListener('pointercancel', leave);
	return {
		destroy() {
			node.removeEventListener('pointerover', over);
			node.removeEventListener('pointerdown', over);
			node.removeEventListener('pointerleave', leave);
			node.removeEventListener('pointercancel', leave);
			if (shownFor && node.contains(shownFor)) hide();
		}
	};
}

/** An hour of the clock as a stretch of time: "7 AM to 8 AM", and the day's last "11 PM to midnight". */
export function hourSpan(hour: number, label: (h: number) => string): string {
	return `${label(hour)} to ${hour % 24 === 23 ? 'midnight' : label(hour + 1)}`;
}
