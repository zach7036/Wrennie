/**
 * Words Review's pages share. The location model gives each bird a number from 0 to 100 for a place
 * and a week: how often people near there report it then (not a chance that it is there). It is
 * never shown bare: what it means is said first, and the number follows in brackets, with the
 * scale it is on (a plain "31 of 100" reads as a count of something).
 */

/** How often people near the station report a bird that scores `n`, as a clause after "people near you". */
export function reported(n: number): string {
	if (n >= 50) return 'report it regularly';
	return n >= 10 ? 'report it only now and then' : 'hardly ever report it';
}

/** The number with its scale: "31 on a scale of 0 to 100". */
export const onScale = (n: number) => `${Math.round(n)} on a scale of 0 to 100`;

/** The same, to follow the words that say what it means: " (31 on a scale of 0 to 100)". */
export const outOf100 = (n: number) => ` (${onScale(n)})`;

/** "today", "yesterday" or "on Dec 15": a day as it reads inside a sentence (`word` is the day as `dayWord` gives it). */
export function onDay(word: string): string {
	return word === 'Today' || word === 'Yesterday' ? word.toLowerCase() : `on ${word}`;
}
