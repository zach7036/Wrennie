/**
 * What the app a station moved from is called. BirdNET is the model that names the birds, in
 * BirdNET-Pi, in BirdNET-Pi Enhanced and in Wrennie alike: the app is called by its full name, so
 * the two are never taken for each other. The station says which one stands on its computer; with
 * none there (a backup brought from elsewhere, say) it is plain "BirdNET-Pi".
 */
import { auth } from './auth.svelte';

export const PLAIN = 'BirdNET-Pi';

/** "BirdNET-Pi" as a name in a sentence: not part of a folder's path or of a longer name. */
const IN_A_SENTENCE = /(?<![\w/\\-])BirdNET-Pi(?![\w/\\-]| Enhanced)/g;

/** ``text`` (words kept as data, or the station's own) with the old app called by its name. */
export function named(text: string): string {
	const name = oldApp();
	return name === PLAIN || !text ? text : text.replace(IN_A_SENTENCE, name);
}

/** "BirdNET-Pi Enhanced" on a computer that has it, "BirdNET-Pi" otherwise. */
export function oldApp(): string {
	return auth.me?.old_app || PLAIN;
}

/** What the old app's menu calls the page its System Controls and File Manager are on: Enhanced says
 *  "Settings", the others "Tools". Where it isn't known which one it is, both are said. */
export function oldTools(): string {
	return oldApp() === PLAIN ? 'Tools (Settings in BirdNET-Pi Enhanced)' : 'Settings';
}
