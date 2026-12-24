/**
 * A page's choices, kept in its address: which filter, sort, tab, day or opened list, and what was
 * typed into its find box. So Back returns to the page as it was left, a reload keeps it, and a
 * link can open it that way.
 *
 * A choice at its usual value isn't written, so the plain address is the page as it first opens.
 * Changing a choice replaces the address in place: it adds no step to the browser's history, so
 * Back still leaves the page in one press.
 */

import { goto } from '$app/navigation';
import { page } from '$app/state';

type Value = string | number | boolean;
/** For a choice with a fixed set of answers: anything else in the address reads as the usual one. */
type Allowed<T> = Partial<{ [K in keyof T]: readonly T[K][] }>;

function read<T extends Record<string, Value>>(usual: T, allowed: Allowed<T>, params: URLSearchParams): T {
	const out: Record<string, Value> = { ...usual };
	for (const key of Object.keys(usual)) {
		const text = params.get(key);
		if (text === null) continue;
		const normal = usual[key];
		let value: Value;
		if (typeof normal === 'boolean') value = text === '1';
		else if (typeof normal === 'number') {
			value = Number(text);
			if (!Number.isFinite(value)) continue;
		} else value = text;
		const among = allowed[key as keyof T] as readonly Value[] | undefined;
		if (among && !among.includes(value)) continue;
		out[key] = value;
	}
	return out as T;
}

/**
 * The choices of the page being shown: `usual` names each one with the value it has when the
 * address doesn't say. Read them from `.value` (they follow the address, and a change shows at
 * once); change them with `.set`. Call it while the page is being set up.
 */
export function choices<T extends Record<string, Value>>(usual: T, allowed: Allowed<T> = {}) {
	// What was just chosen, until the address has caught up: so a choice shows at once.
	let ahead = $state<Partial<T> | null>(null);
	const value = $derived<T>({ ...read(usual, allowed, page.url.searchParams), ...(ahead ?? {}) });
	let timer: ReturnType<typeof setTimeout> | undefined;
	let turn = 0;

	async function write() {
		clearTimeout(timer);
		timer = undefined;
		const mine = ++turn;
		const params = new URLSearchParams(page.url.search);
		for (const [key, v] of Object.entries(ahead ?? {})) {
			if (v === usual[key] || v === '' || v === undefined) params.delete(key);
			else params.set(key, v === true ? '1' : v === false ? '0' : String(v));
		}
		const text = params.toString();
		const hash = page.url.hash;
		try {
			await goto(`${page.url.pathname}${text ? `?${text}` : ''}${hash}`, { replaceState: true, keepFocus: true, noScroll: true });
		} finally {
			if (mine === turn && !timer) ahead = null;
		}
	}

	return {
		get value(): T {
			return value;
		},
		/** Change some choices. `soon`: something being typed, written to the address once it pauses. */
		set(changes: Partial<T>, { soon = false }: { soon?: boolean } = {}) {
			ahead = { ...(ahead ?? {}), ...changes };
			clearTimeout(timer);
			if (soon) timer = setTimeout(write, 350);
			else void write();
		},
		/** The address of this page with these choices: for a link that opens it that way. */
		href(changes: Partial<T> = {}): string {
			const params = new URLSearchParams();
			for (const [key, v] of Object.entries({ ...value, ...changes })) {
				if (v !== usual[key] && v !== '') params.set(key, v === true ? '1' : v === false ? '0' : String(v));
			}
			const text = params.toString();
			return `${page.url.pathname}${text ? `?${text}` : ''}`;
		}
	};
}

/**
 * Where each page was scrolled to, so Back returns to the same spot. The browser tries this by
 * itself, but a page's content arrives a moment after the page does, when there is nothing yet to
 * scroll to; so the spot is kept here and gone to once the page is tall enough. The app's shell
 * calls these (see routes/+layout.svelte).
 */
const spots = new Map<number, number>();
/** What the reader does to scroll by themselves. */
const BY_HAND = ['wheel', 'touchstart', 'keydown', 'pointerdown'];
let showing: number | null = null;
let settling = 0;

const entry = (): number | null => {
	const index = history.state?.['sveltekit:history'];
	return typeof index === 'number' ? index : null;
};

/** The page was scrolled: remember where, for the step of the browser's history being shown. */
export function scrolled() {
	if (showing !== null) spots.set(showing, window.scrollY);
}

/** A page is being left: what happens to the scroll from here on isn't its doing. */
export function leaving() {
	showing = null;
	settling++;
}

/** A page has appeared. With `back`, it was returned to with Back or Forward: go to where it was. */
export function arrived(back: boolean) {
	const index = entry();
	const turn = ++settling;
	const spot = back && index !== null ? (spots.get(index) ?? 0) : 0;
	if (spot <= 0) {
		showing = index;
		return;
	}
	const started = Date.now();
	const stop = () => {
		settling++; // the reader is scrolling themselves: leave them to it
		showing = index;
	};
	const done = () => {
		for (const name of BY_HAND) window.removeEventListener(name, stop);
	};
	for (const name of BY_HAND) window.addEventListener(name, stop, { once: true, passive: true });
	const look = () => {
		if (turn !== settling) return done();
		const room = document.documentElement.scrollHeight - window.innerHeight;
		if (room >= spot - 1 || Date.now() - started > 4000) {
			window.scrollTo(0, Math.min(spot, Math.max(0, room)));
			// Pictures and late parts can still push things down: stay on the spot a little longer.
			if (room >= spot - 1 && Date.now() - started < 1200 && Math.abs(window.scrollY - spot) > 2) return void setTimeout(look, 80);
			showing = index;
			return done();
		}
		setTimeout(look, 60);
	};
	look();
}

/**
 * A page was opened at one of its parts (…#data): go to it, and light it up for a moment. The part can
 * appear a moment after the page does, and a picture or a chart that arrives above it pushes it down;
 * so it is waited for, and followed while the page settles, unless the reader scrolls themselves.
 */
export function land(id: string) {
	const turn = settling; // (another page ends it)
	const started = Date.now();
	let part: Element | null = null;
	let aim = NaN;
	let theirs = false;
	const stop = () => (theirs = true);
	for (const name of BY_HAND) window.addEventListener(name, stop, { once: true, passive: true });
	const look = () => {
		const ours = !theirs && turn === settling;
		const target = ours ? document.getElementById(id) : null;
		if (target) {
			const found = target.closest('section, .card') ?? target;
			if (found !== part) {
				part = found;
				found.classList.add('spotlight');
				setTimeout(() => found.classList.remove('spotlight'), 2400);
			}
			const at = found.getBoundingClientRect().top + window.scrollY;
			if (!(Math.abs(at - aim) <= 2)) {
				aim = at;
				found.scrollIntoView({ block: 'start', behavior: 'smooth' });
			}
		}
		if (ours && Date.now() - started < 4000) setTimeout(look, 100);
		else for (const name of BY_HAND) window.removeEventListener(name, stop);
	};
	look();
}
