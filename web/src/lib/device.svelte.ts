/**
 * Pop-ups on the device in hand: whether this browser gets the station's alerts, and turning them
 * on and off.
 *
 * Browsers only allow it on a secure page: Wrennie over https, or on the station itself. At home a
 * station is nearly always at a plain http address, so there a computer is asked by a page of
 * Wrennie's website instead (`alerts.html` there, which is over https), opened in a small window.
 * What the browser answers is handed straight back to this page and saved on the station. The
 * alerts themselves never go through the website.
 */
import type { IconName } from '$components/Icon.svelte';
import { api, type NotifyTarget } from './api';

/** Wrennie's website. */
export const SITE = 'https://zach7036.github.io/wrennie/';
const KEPT = 'wrennie.popups'; // this browser's own address at its push service, when the website asked for it

export type PopupMode = 'checking' | 'insecure' | 'unsupported' | 'unavailable' | 'denied' | 'off' | 'busy' | 'on';

/** What someone would call the thing this page is open on. */
export function deviceWord(): 'computer' | 'phone' | 'tablet' {
	const agent = navigator.userAgent;
	if (/iPhone|iPod/.test(agent) || (/Android/.test(agent) && /Mobile/.test(agent))) return 'phone';
	// (An iPad says it is a Mac, but no Mac can be touched.)
	if (/iPad|Android/.test(agent) || (/Macintosh/.test(agent) && navigator.maxTouchPoints > 1)) return 'tablet';
	return 'computer';
}

/** Whether an address is one only a home network (or someone's own private one) has. The website's page goes by the same. */
export function atHome(host: string): boolean {
	const name = host.toLowerCase().replace(/^\[|\]$/g, '');
	if (name.includes(':')) return name === '::1' || /^f[cde]/.test(name);
	const parts = name.split('.');
	if (parts.length === 4 && parts.every((p) => /^\d{1,3}$/.test(p))) {
		const [a, b] = parts.map(Number);
		return a === 10 || a === 127 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || (a === 169 && b === 254) || (a === 100 && b >= 64 && b <= 127);
	}
	return parts.length === 1 || /\.(local|localhost|lan|home|internal|localdomain|box|home\.arpa|ts\.net)$/.test(name);
}

/** The drawing beside a place alerts go. */
export const PLACE_ICONS: Record<NotifyTarget['kind'], IconName> = {
	push: 'screen',
	phone: 'phone',
	email: 'mail',
	apprise: 'bell',
	mqtt: 'home',
	birdweather: 'globe',
	webhook: 'link',
	monitor: 'now'
};

/** What a place alerts go is called. Pop-ups go to every browser that asked: they are named by whether this one did. */
export function placeName(t: NotifyTarget, devices: number, popups: Popups): string {
	if (t.kind !== 'push') return t.name;
	const here = popups.mode === 'on';
	const others = devices - (here ? 1 : 0);
	if (!here) return others === 1 ? 'Another browser or device' : `${others} other browsers or devices`;
	return `This ${deviceWord()}${others < 1 ? '' : ` and ${others} more`}`;
}

/**
 * Whether the browser says yes to alerts from this page. Most put a question on the screen. Edge
 * doesn't for an address it isn't familiar with: it puts a crossed-out bell in the address bar, and
 * takes that away too when it is asked again. So Edge is asked once, `atTheBell` says where to press,
 * and the answer is waited for however it is given.
 */
let asked = false;
async function allowed(atTheBell: () => void): Promise<'granted' | 'denied' | 'default'> {
	const edge = /\bEdg\//.test(navigator.userAgent);
	let answer: NotificationPermission | null = null;
	if (Notification.permission === 'default' && !(edge && asked)) void Notification.requestPermission().then((a) => (answer = a));
	asked = true;
	for (let waited = 0; Notification.permission === 'default'; waited += 200) {
		if (edge) {
			if (waited === 400) atTheBell();
		} else if (answer === 'default') return 'default';
		await new Promise((later) => setTimeout(later, 200));
	}
	return Notification.permission;
}

function bytes(base64url: string): Uint8Array {
	const padded = (base64url + '='.repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
	return Uint8Array.from(atob(padded), (c) => c.charCodeAt(0));
}

const kept = {
	get: () => {
		try {
			return localStorage.getItem(KEPT);
		} catch {
			return null;
		}
	},
	set: (endpoint: string | null) => {
		try {
			if (endpoint) localStorage.setItem(KEPT, endpoint);
			else localStorage.removeItem(KEPT);
		} catch {
			/* not remembered: the page will offer to turn them on again */
		}
	}
};

export class Popups {
	mode = $state<PopupMode>('checking');
	/** What came of the last press, or what to press next, in plain words, when there is something to say. */
	note = $state<string | null>(null);
	#key: string | null = null;

	async check() {
		const secure = window.isSecureContext;
		if (!secure && (deviceWord() !== 'computer' || !atHome(location.hostname))) return void (this.mode = 'insecure');
		if (secure && (!('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window))) return void (this.mode = 'unsupported');
		try {
			const info = await api.pushInfo();
			if (!info.available || !info.public_key) return void (this.mode = 'unavailable');
			this.#key = info.public_key;
			if (secure && Notification.permission === 'denied') return void (this.mode = 'denied');
			const endpoint = secure ? (await (await navigator.serviceWorker.ready).pushManager.getSubscription())?.endpoint : kept.get();
			this.mode = endpoint && (await api.pushHere(endpoint)).on ? 'on' : 'off';
		} catch {
			this.mode = 'unavailable';
		}
	}

	/** Ask the browser for alerts, and tell the station. Call from a press: browsers only ask then. True once they are on. */
	async turnOn(): Promise<boolean> {
		if (!this.#key || this.mode === 'busy') return false;
		this.mode = 'busy';
		this.note = null;
		try {
			const done = window.isSecureContext ? await this.#here(this.#key) : await this.#throughTheSite(this.#key);
			if (done) this.mode = 'on';
			else if (this.mode === 'busy') this.mode = 'off';
			return done;
		} catch (e) {
			this.mode = 'off';
			this.note = e instanceof Error ? e.message : String(e);
			return false;
		}
	}

	async turnOff(): Promise<boolean> {
		this.mode = 'busy';
		this.note = null;
		try {
			const sub = window.isSecureContext ? await (await navigator.serviceWorker.ready).pushManager.getSubscription() : null;
			const endpoint = sub?.endpoint ?? kept.get();
			if (endpoint) await api.pushUnsubscribe(endpoint);
			await sub?.unsubscribe().catch(() => {});
			kept.set(null);
			this.mode = 'off';
			return true;
		} catch (e) {
			this.mode = 'on';
			this.note = e instanceof Error ? e.message : String(e);
			return false;
		}
	}

	async #save(sub: PushSubscriptionJSON) {
		await api.pushSubscribe({ endpoint: sub.endpoint!, keys: sub.keys as Record<string, string> });
	}

	async #here(key: string): Promise<boolean> {
		const answer = await allowed(
			() => (this.note = 'Press the crossed-out bell at the start of Edge’s address bar, then press Allow. No bell there? Reload this page and try again.')
		);
		this.note = null;
		if (answer === 'default') this.note = 'Your browser needs an answer first. Press it again, and choose Allow.';
		if (answer === 'denied') this.mode = 'denied';
		if (answer !== 'granted') return false;
		const manager = (await navigator.serviceWorker.ready).pushManager;
		await this.#save((await manager.subscribe({ userVisibleOnly: true, applicationServerKey: bytes(key) as BufferSource })).toJSON());
		return true;
	}

	async #throughTheSite(key: string): Promise<boolean> {
		const site = new URL(SITE).origin;
		const asked = `${SITE}alerts.html#station=${encodeURIComponent(location.origin)}&key=${encodeURIComponent(key)}`;
		const small = window.open(asked, 'wrennie-popups', `popup,width=500,height=600,left=${Math.max(0, screenX + (outerWidth - 500) / 2)},top=${Math.max(0, screenY + 80)}`);
		if (!small) {
			this.note = 'Your browser stopped a window from opening. Allow it (look for a sign at the end of the address bar), then press Turn on again.';
			return false;
		}
		const sub = await new Promise<PushSubscriptionJSON | null>((answer) => {
			const finish = (value: PushSubscriptionJSON | null) => {
				removeEventListener('message', hear);
				clearInterval(watch);
				answer(value);
			};
			const hear = (e: MessageEvent) => {
				if (e.origin === site && e.source === small && e.data?.wrennie === 'subscription' && /^https:/.test(e.data.subscription?.endpoint ?? '')) finish(e.data.subscription);
			};
			const watch = setInterval(() => small.closed && finish(null), 400);
			addEventListener('message', hear);
		});
		if (!sub) {
			this.note = 'The window was closed before alerts were turned on.';
			return false;
		}
		try {
			await this.#save(sub);
		} catch (e) {
			small.postMessage({ wrennie: 'not saved' }, site);
			throw e;
		}
		kept.set(sub.endpoint!);
		small.postMessage({ wrennie: 'saved' }, site); // (it says so, and closes)
		return true;
	}
}
