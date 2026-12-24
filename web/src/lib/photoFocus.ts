/**
 * Showing a bird's photo in a box of another shape (a wide card, a square, a round avatar) without
 * cutting the bird. A plain crop fills the box from the middle of the photo, which loses a crest, a
 * tail or a whole head. Here one rule frames every picture in the app:
 *
 * - each photo is studied once, in the browser, for what stands out in it: sharp edges, in
 *   brightness or in colour (a red crest on green leaves is as much an edge as black on white);
 * - towards the box's shape, only strips of plain background are trimmed, the strips between the
 *   photo's edge and the first thing that stands out, and a little air is left beside that;
 * - when that isn't enough to fill the box, nothing more is cut: the whole of what is left is shown
 *   at the largest size that fits, and the gaps are filled with a blurred copy of the same photo.
 *   A photo that couldn't be studied, or that is busy to its edges, is shown whole in the same way.
 *
 * One exception, for pictures too small for that to read (the little round ones in lists): there a
 * photo that can't be trimmed to fit fills its tile from around the middle of what stands out,
 * starting above its top in a tall photo, where the head is.
 */

/**
 * What stands out in a photo, as fractions of its width and height: the box around it (everything
 * outside is plain background), its middle, and the photo's own shape (width ÷ height).
 */
export interface Subject {
	top: number;
	bottom: number;
	left: number;
	right: number;
	aspect: number;
	/** The middle of what stands out. */
	cx: number;
	cy: number;
}

const STUDY = 72; // pixels along the photo's longer side when it is studied (plenty for an outline)
const TOP = 0.02; // the strongest fiftieth of the photo sets what "stands out" is measured against
const LINE = 0.3; // a strip is plain while nothing in it reaches this share of that
const AIR = 0.035; // plain background left beside what stands out, as a share of the photo
const NEAR = 1.07; // a shape this close to the box's fills it: the sliver trimmed comes out of the air
/** A picture whose shorter side is at most this many pixels is too small to show a photo with gaps. */
export const SMALL = 72;
const STORE = 'wrennie.photo-subjects.v2';

const clamp = (v: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, v));

/** What stands out in a loaded photo, or null when the photo can't be read (or nothing in it does). */
export function subjectOf(img: HTMLImageElement): Subject | null {
	const W = img.naturalWidth;
	const H = img.naturalHeight;
	if (!W || !H) return null;
	const w = Math.max(8, W >= H ? STUDY : Math.round((STUDY * W) / H));
	const h = Math.max(8, W >= H ? Math.round((STUDY * H) / W) : STUDY);
	const canvas = document.createElement('canvas');
	canvas.width = w;
	canvas.height = h;
	const ctx = canvas.getContext('2d', { willReadFrequently: true });
	if (!ctx) return null;
	ctx.imageSmoothingQuality = 'high';
	ctx.drawImage(img, 0, 0, w, h);
	const d = ctx.getImageData(0, 0, w, h).data;
	// How sharply each point differs from its neighbours, in red, green and blue together.
	const edge = new Float32Array(w * h);
	for (let y = 1; y < h - 1; y++) {
		for (let x = 1; x < w - 1; x++) {
			const i = (y * w + x) * 4;
			let m = 0;
			for (let o = 0; o < 3; o++) m += Math.hypot(d[i + 4 + o] - d[i - 4 + o], d[i + w * 4 + o] - d[i - w * 4 + o]);
			edge[y * w + x] = m;
		}
	}
	// Evened out over a small neighbourhood, so a speck of noise isn't taken for a bird.
	const even = new Float32Array(w * h);
	for (let y = 0; y < h; y++) {
		for (let x = 0; x < w; x++) {
			let total = 0;
			let n = 0;
			for (let j = Math.max(0, y - 2); j <= Math.min(h - 1, y + 2); j++) {
				for (let i = Math.max(0, x - 2); i <= Math.min(w - 1, x + 2); i++) {
					total += edge[j * w + i];
					n++;
				}
			}
			even[y * w + x] = total / n;
		}
	}
	const strongest = Float32Array.from(even).sort()[Math.max(0, Math.floor(w * h * (1 - TOP)) - 1)];
	if (!(strongest > 0)) return null;
	const line = strongest * LINE;
	const column = (x: number) => {
		let m = 0;
		for (let y = 0; y < h; y++) m = Math.max(m, even[y * w + x]);
		return m;
	};
	const row = (y: number) => {
		let m = 0;
		for (let x = 0; x < w; x++) m = Math.max(m, even[y * w + x]);
		return m;
	};
	// From each edge inwards, the strips in which nothing stands out (never past the middle).
	let x0 = 0;
	let x1 = w;
	let y0 = 0;
	let y1 = h;
	while (x0 < w / 2 && column(x0) < line) x0++;
	while (x1 > w / 2 && column(x1 - 1) < line) x1--;
	while (y0 < h / 2 && row(y0) < line) y0++;
	while (y1 > h / 2 && row(y1 - 1) < line) y1--;
	// The middle of what stands out most, leaning a little to the middle of the photo.
	let sx = 0;
	let sy = 0;
	let st = 0;
	for (let y = 0; y < h; y++) {
		for (let x = 0; x < w; x++) {
			const v = Math.max(0, even[y * w + x] - strongest * 0.45) * (1 - 0.6 * Math.hypot(x / w - 0.5, y / h - 0.5));
			sx += v * x;
			sy += v * y;
			st += v;
		}
	}
	return {
		left: x0 / w,
		right: x1 / w,
		top: y0 / h,
		bottom: y1 / h,
		aspect: W / H,
		cx: st > 0 ? clamp(sx / st / w) : 0.5,
		cy: st > 0 ? clamp(sy / st / h) : 0.5
	};
}

/** Where to put the photo in its box (as CSS percentages of the box), and on which sides it leaves
 * gaps for the blurred copy: across ('x'), above and below ('y') or none. */
export interface Frame {
	left: string;
	top: string;
	width: string;
	height: string;
	gaps: 'x' | 'y' | null;
}

/** How much plain background to take from each end of one side (`before`, `after` are what is plain
 * there, as shares of that side) to lose the share `need`: from both ends in proportion, and never
 * more than there is. */
function trim(before: number, after: number, need: number): [number, number] {
	const can = Math.min(need, before + after);
	if (can <= 0) return [0, 0];
	const first = Math.min(before, Math.max(can - after, (can * before) / (before + after)));
	return [first, can - first];
}

/**
 * A photo of shape `aspect` in a box of shape `box` (each width ÷ height), given what stands out in
 * it (`s`; null: nobody knows, so nothing is plain). Works in the photo's own units (its width `a`,
 * its height 1). `small` is a picture too small to be shown with gaps (see the top of this file).
 */
export function frame(s: Subject | null, aspect: number, box: number, small = false): Frame {
	const a = s?.aspect ?? aspect;
	// The window onto the photo: all of it, less what plain background can go towards the box's shape.
	let x0 = 0;
	let x1 = a;
	let y0 = 0;
	let y1 = 1;
	if (s && a > box) {
		const [l, r] = trim(Math.max(0, s.left - AIR), Math.max(0, 1 - s.right - AIR), 1 - box / a);
		x0 = l * a;
		x1 = (1 - r) * a;
	} else if (s && a < box) {
		const [t, b] = trim(Math.max(0, s.top - AIR), Math.max(0, 1 - s.bottom - AIR), 1 - a / box);
		y0 = t;
		y1 = 1 - b;
	}
	const shape = (x1 - x0) / (y1 - y0);
	// What the box shows: a rectangle of its own shape, in the photo's units.
	let w: number;
	let h: number;
	let left: number;
	let top: number;
	const wide = shape > box; // what is left is still wider than the box (otherwise taller, or just right)
	if (shape / box < NEAR && box / shape < NEAR) {
		// As good as the box's shape: the sliver over comes off both ends alike.
		w = wide ? (y1 - y0) * box : x1 - x0;
		h = w / box;
		left = (x0 + x1 - w) / 2;
		top = (y0 + y1 - h) / 2;
	} else if (small) {
		// Too small for gaps: the tile is filled from around the middle of what stands out.
		h = wide ? 1 : a / box;
		w = h * box;
		left = wide ? clamp((s?.cx ?? 0.5) * a - w / 2, 0, a - w) : 0;
		top = wide ? 0 : s ? clamp(s.top - 0.04, 0, 1 - h) : (1 - h) / 2;
	} else {
		// Nothing more is cut: all of what is left, at the largest size that fits, with gaps beside it.
		w = wide ? x1 - x0 : (y1 - y0) * box;
		h = w / box;
		left = (x0 + x1 - w) / 2;
		top = (y0 + y1 - h) / 2;
	}
	const pct = (v: number) => `${(v * 100).toFixed(2)}%`;
	return {
		left: pct(-left / w),
		top: pct(-top / h),
		width: pct(a / w),
		height: pct(1 / h),
		gaps: w > a + 1e-6 ? 'x' : h > 1 + 1e-6 ? 'y' : null
	};
}

// Each photo is studied once and remembered (on this device), so lists of birds open framed at once.
let memory: Record<string, Subject | null> | null = null;

function remembered(): Record<string, Subject | null> {
	if (memory) return memory;
	try {
		memory = JSON.parse(localStorage.getItem(STORE) ?? '{}') ?? {};
	} catch {
		memory = {};
	}
	return memory!;
}

/** What stands out in photo `key` if it has been worked out already (undefined if not yet). */
export function knownSubject(key: string): Subject | null | undefined {
	return remembered()[key];
}

/** Work out (and remember) what stands out in photo `key`, now loaded as `img`. */
export function studySubject(key: string, img: HTMLImageElement): Subject | null {
	let found: Subject | null = null;
	try {
		found = subjectOf(img);
	} catch {
		found = null; // unreadable: shown whole
	}
	const all = remembered();
	all[key] = found;
	try {
		localStorage.setItem(STORE, JSON.stringify(all));
		localStorage.removeItem('wrennie.photo-subjects.v1'); // (what an older version made of each photo)
	} catch {
		/* private browsing or full: studied again next time */
	}
	return found;
}
