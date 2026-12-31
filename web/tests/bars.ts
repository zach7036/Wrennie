import type { Page } from '@playwright/test';

/**
 * Whatever has only just come into view is all there. Text half faded in reads as too faint, and
 * whether a look falls within those few tenths of a second depends on how fast the computer is.
 * (What never ends, like a pulse, isn't waited for, and nothing is waited for longer than 5 seconds.)
 */
export async function fadedIn(page: Page) {
	await page.evaluate(() =>
		Promise.race([
			Promise.allSettled(
				document
					.getAnimations()
					.filter((a) => Number.isFinite(Number(a.effect?.getComputedTiming().endTime)))
					.map((a) => a.finished)
			),
			new Promise((over) => setTimeout(over, 5_000))
		]).then(() => undefined)
	);
}

/**
 * Nothing that can be pressed is left half under the bars that stay at the window's edges (the bar
 * along the top, a phone's tabs, the player, a bar that sticks while a page scrolls).
 *
 * Where a page has been scrolled, a button in it can lie partly behind one of a bar's own buttons.
 * Nobody can press it there, and a moment's scrolling brings it out; but axe's target-size rule
 * measures the sliver left showing between the bar's buttons as though that were all of the
 * button there is. And a link a line of text tall, which the rule passes for the clear space around
 * it, fails where the page has stopped with it right under one of a bar's buttons. Whether a test
 * meets either depends on where the page happens to stand and on the day's data, which is no way to
 * pass or fail.
 *
 * So, before axe looks: the page is nudged, a few pixels at a time, until every control is clear
 * of the bars' controls, shows enough of itself beside them to press, or is wholly behind a bar. A
 * page where that is so already isn't moved, and one that can't be cleared is left where it was,
 * for axe to say so.
 */
export async function clearOfBars(page: Page) {
	await fadedIn(page);
	await page.evaluate(() => {
		const pressable = 'a[href], button, input, select, textarea, summary, [tabindex]:not([tabindex="-1"])';
		/** The nearest thing around an element that stays put while the page scrolls, if any. */
		const bar = (el: Element): Element | null => {
			for (let n: Element | null = el; n && n !== document.body; n = n.parentElement) {
				const position = getComputedStyle(n).position;
				if (position === 'fixed' || position === 'sticky') return n;
			}
			return null;
		};
		const shown = [...document.querySelectorAll<HTMLElement>(pressable)].filter((el) => el.getClientRects().length > 0);
		const held = shown.map((el) => ({ el, bar: bar(el) }));
		const ofBars = held.filter((h) => h.bar);
		const ofPage = held.filter((h) => !h.bar).map((h) => h.el);
		const bars = [...new Set(ofBars.map((h) => h.bar as Element))];
		const touches = (a: DOMRect, b: DOMRect) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
		const within = (a: DOMRect, b: DOMRect) => a.left >= b.left && a.right <= b.right && a.top >= b.top && a.bottom <= b.bottom;
		const half = () => {
			const barRects = bars.map((b) => b.getBoundingClientRect());
			const controls = ofBars.map((h) => h.el.getBoundingClientRect());
			return ofPage.some((el) => {
				const r = el.getBoundingClientRect();
				if (r.bottom <= 0 || r.top >= innerHeight) return false;
				if (barRects.some((b) => within(r, b))) return false;
				// (Something under 24 px one way needs that much clear of a bar's controls to make it up.)
				const short = Math.max(0, 24 - Math.min(r.width, r.height));
				const reach = (c: DOMRect) => (short ? new DOMRect(c.left - short, c.top - short, c.width + 2 * short, c.height + 2 * short) : c);
				const over = controls.map(reach).filter((c) => touches(r, c));
				if (!over.length) return false;
				if (short) return true; // (the part of it showing beside them is no taller than it is)
				// Enough of it left showing on one side of them to press (24 px, the rule's own measure)?
				const room = Math.max(
					Math.min(...over.map((c) => c.top)) - r.top,
					r.bottom - Math.max(...over.map((c) => c.bottom)),
					Math.min(...over.map((c) => c.left)) - r.left,
					r.right - Math.max(...over.map((c) => c.right))
				);
				return room < 24;
			});
		};
		if (!half()) return;
		const from = scrollY;
		for (const step of [6, -6]) {
			for (let n = 0; n < 40 && half(); n++) {
				const before = scrollY;
				window.scrollBy({ top: step, behavior: 'instant' });
				if (scrollY === before) break; // (the page's end)
			}
			if (!half()) return;
			window.scrollTo({ top: from, behavior: 'instant' });
		}
	});
}
