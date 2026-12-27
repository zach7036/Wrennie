/**
 * Setting up a phone. A code on the screen opens a page of Wrennie's website on the phone
 * (`phone.html` there: a phone only takes alerts from an https page), which asks the phone. That page
 * then opens this station's own `/phone` page, over the network at home, with what the phone answered.
 */
import type { PhoneAnswer, PhoneCode } from './api';
import { atHome, SITE } from './device.svelte';

const LONGEST = 213; // what one code holds (see qr.ts)

/**
 * The page the phone opens, or null when a phone couldn't bring its answer back here. All it is told
 * is after the #, which a browser keeps to itself: the code, the station's key and its address. Where
 * that is a name, the number at home comes after it (`~192.168.1.20:8390`): not every phone finds a
 * name ending in .local, but the name stays the same, and is what a press on an alert opens.
 */
export function phonePage({ code, key, home }: PhoneCode, here: string = location.origin): string | null {
	const { hostname } = new URL(here);
	const byNumber = /^[\d.]+$/.test(hostname);
	const alone = /^(localhost|127\.|\[::1\])/.test(hostname); // (only this computer finds the station there)
	const at = alone ? home : here;
	if (!at || (!home && !atHome(hostname))) return null;
	const page = `${SITE}phone.html#${code}.${key}.`;
	const both = home && at !== home && !byNumber ? `${page}${at}~${home.replace('http://', '')}` : page + at;
	return both.length <= LONGEST ? both : page + (home ?? at);
}

/** What the phone's page put in the address of `/phone`: the code, and the phone's answer. */
export function readAnswer(hash: string): { code: string; answer: PhoneAnswer } | null {
	const [, code, told] = hash.match(/^#([a-z0-9]{16})\.([\w-]+)$/) ?? [];
	if (!code) return null;
	try {
		const { name, endpoint, p256dh, auth } = JSON.parse(atob(told.replace(/-/g, '+').replace(/_/g, '/')));
		return endpoint && p256dh && auth ? { code, answer: { name: String(name), push: { endpoint, p256dh, auth } } } : null;
	} catch {
		return null; // cut short on the way
	}
}
