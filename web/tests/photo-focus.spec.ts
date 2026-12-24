import { expect, test } from '@playwright/test';
import { frame, type Frame, type Subject } from '../src/lib/photoFocus';

// How a bird's photo is framed in a box of another shape (photoFocus.ts), by the app's one rule:
// only plain background is trimmed, and where that isn't enough the photo is shown whole.
// Plain arithmetic, so it runs once, not in every browser setup. (What "stands out" in a real
// photo, and so what counts as plain, is tried in a browser: see bird-photos.spec.ts.)
test.describe('framing a bird photo', () => {
	test.skip(({ isMobile, colorScheme }) => isMobile || colorScheme === 'dark', 'the same everywhere');

	const card = 1.49; // a card on the Birds page: wider than tall
	/** What stands out in a photo; unless said otherwise, the photo is busy to all four edges. */
	const photo = (s: Partial<Subject>): Subject => ({ top: 0, bottom: 1, left: 0, right: 1, aspect: 1, cx: 0.5, cy: 0.5, ...s });
	const pct = (v: string) => Number(v.replace('%', '')) / 100;
	// Where a point of the photo (a fraction of its width or height) lands in the box, 0 to 1.
	const across = (f: Frame, x: number) => pct(f.left) + x * pct(f.width);
	const down = (f: Frame, y: number) => pct(f.top) + y * pct(f.height);
	const EDGE = 0.0002; // (the CSS is written to two decimals of a percent)

	test('plain background at the sides is trimmed, so a small bird on a wide photo fills a square', () => {
		const s = photo({ left: 0.35, right: 0.65, top: 0.2, bottom: 0.8, aspect: 1.5 });
		const f = frame(s, s.aspect, 1);
		expect(f.gaps).toBeNull();
		expect(down(f, 0)).toBeLessThanOrEqual(EDGE); // the photo covers the box, top to bottom
		expect(down(f, 1)).toBeGreaterThanOrEqual(1 - EDGE);
		expect(across(f, s.left)).toBeGreaterThan(0); // and all that stands out is inside it
		expect(across(f, s.right)).toBeLessThan(1);
	});

	test('a photo busy to its edges is never cut: a tall one is shown whole in a square, crest and tail', () => {
		const s = photo({ aspect: 0.76 });
		const f = frame(s, s.aspect, 1);
		expect(f.gaps).toBe('x'); // narrower than the box: blurred copies of it fill the sides
		expect(down(f, 0)).toBeGreaterThanOrEqual(-EDGE);
		expect(down(f, 1)).toBeLessThanOrEqual(1 + EDGE);
		expect(across(f, 0)).toBeGreaterThanOrEqual(0);
		expect(across(f, 1)).toBeLessThanOrEqual(1);
	});

	test('trimming stops at what stands out: plain sky over a crest goes, the crest stays, with air above it', () => {
		const s = photo({ top: 0.2, aspect: 0.75 });
		const f = frame(s, s.aspect, 1);
		expect(down(f, s.top)).toBeGreaterThan(0.02); // the top of what stands out, with a little air over it
		expect(down(f, 0.1)).toBeLessThan(0); // plain sky above that: out of the picture
		expect(down(f, 1)).toBeLessThanOrEqual(1 + EDGE); // nothing is taken from the busy foot of the photo
		expect(f.gaps).toBe('x'); // still taller than the box: shown whole from there down, not cut to fit
	});

	test('a wide photo, busy to its edges, is shown whole in a wide card that is not quite as wide', () => {
		const s = photo({ aspect: 2 });
		const f = frame(s, s.aspect, card);
		expect(f.gaps).toBe('y');
		expect(across(f, 0)).toBeGreaterThanOrEqual(-EDGE);
		expect(across(f, 1)).toBeLessThanOrEqual(1 + EDGE);
	});

	test('a shape as good as the box’s fills it: the sliver that goes is no more than the air around a bird', () => {
		const s = photo({ aspect: 1.55 });
		const f = frame(s, s.aspect, card);
		expect(f.gaps).toBeNull();
		expect(across(f, 0.035)).toBeGreaterThanOrEqual(0);
		expect(across(f, 0.965)).toBeLessThanOrEqual(1);
	});

	test('the smallest pictures are filled: around the middle of what stands out, from above its top in a tall photo', () => {
		const wide = photo({ aspect: 1.6, cx: 0.6 });
		const round = frame(wide, wide.aspect, 1, true);
		expect(round.gaps).toBeNull();
		expect(across(round, 0.6)).toBeCloseTo(0.5, 2);
		const tall = photo({ aspect: 0.5, top: 0.1 });
		const head = frame(tall, tall.aspect, 1, true);
		expect(head.gaps).toBeNull();
		expect(down(head, 0.06)).toBeCloseTo(0, 2); // the box starts a little above the top of what stands out
		expect(down(head, tall.top)).toBeGreaterThan(0); // so a head or a crest is in it
		// The same photos in a picture large enough to show them whole are shown whole.
		expect(frame(wide, wide.aspect, 1).gaps).toBe('y');
	});

	test('a photo is never stretched', () => {
		for (const s of [photo({ aspect: 0.66 }), photo({ aspect: 1.5, left: 0.3, right: 0.7 }), photo({ aspect: 2.2, top: 0.3 })]) {
			for (const box of [card, 1, 0.8]) {
				for (const small of [false, true]) {
					const f = frame(s, s.aspect, box, small);
					expect(pct(f.width) / pct(f.height)).toBeCloseTo(s.aspect / box, 3);
				}
			}
		}
	});

	test('a photo nobody could study is shown whole', () => {
		const f = frame(null, 2, 1);
		expect(f).toEqual({ left: '0.00%', top: '25.00%', width: '100.00%', height: '50.00%', gaps: 'y' });
	});
});
