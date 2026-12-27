/** Plain text helpers with nothing of the app in them (so they can be tested on their own). */

/** Case- and accent-insensitive text for search. */
export const fold = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/**
 * A bird's name with the article English gives it: "a Blue Jay", "an Evening Grosbeak" (and "a
 * Eurasian Wren", "a Ural Owl": it goes by the sound, not the letter).
 */
export function aBird(name: string): string {
	const an = /^(?:[aio]|e(?!u)|u(?!ni|ral|s[aeiu]|t[aeiou]))/i.test(name.trim());
	return `${an ? 'an' : 'a'} ${name}`;
}

/** Under every "Do you hear a …?": a recording often has more than one bird in it. */
export const STILL_YES = 'Answer yes even if you also hear other birds or noises.';
/** After a recording was moved to a bird whose own detection is of the same moment. */
export const COUNTS_ONCE = 'That bird already has a detection at the same moment, so it’s only counted once.';

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/**
 * How well ``text`` answers the question ``q`` (both already folded): 100 for the same words, less
 * for a start, the start of a word, somewhere inside, or all of its words in any order; 0 when it
 * doesn't answer at all.
 */
export function match(q: string, text: string): number {
	if (!q || !text) return 0;
	if (text === q) return 100;
	if (text.startsWith(q)) return 85;
	if (new RegExp(`(^|[^a-z0-9])${escape(q)}`).test(text)) return 65;
	if (text.includes(q)) return 45;
	const words = q.split(/\s+/).filter(Boolean);
	if (words.length > 1 && words.every((w) => text.includes(w))) return 35;
	return 0;
}
