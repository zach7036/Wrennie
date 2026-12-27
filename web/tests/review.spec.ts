import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// Review, as three pages. To check: one question at a time about a bird (its clearest recording,
// when it was heard, and what its number meant then, in words), the three answers and what each
// does (a yes adds or confirms the bird; "No, another bird" drops only that recording and plays the
// next, and after the last the bird is set aside; "Can't tell" changes nothing and isn't asked
// again), what it was instead, the birds with nothing left to play, and spot checks apart from
// them. Your answers: bird by bird, a bird opened to its recordings, an answer changed and taken
// back. Set aside: what the station set aside as unlikely, "It was here", and the birds set aside
// after a no to each recording, asked about again. And the old addresses, which lead to the new
// pages. Every answer a test gives it takes back, with whatever it said of a whole bird and
// whatever it left out, so the station is left as it was.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

let csrf = '';
let started = 0;
let wordsBefore: Record<string, string> = {};
let othersBefore: number[] = [];

interface QueueItem {
	id: number;
	species_id: number;
	sci_name: string;
	common_name: string;
	kind: 'waiting' | 'new' | 'again';
	counts: boolean;
	heard_days: number;
	local_date: string;
	recording?: { n: number; of: number };
	likely_then: number | null;
	like?: { common_name: string; times: number; recording: { clip: unknown } | null } | null;
}
interface Queue {
	total: number;
	items: QueueItem[];
	others: { species_id: number; common_name: string; days: number }[];
}
interface AnsweredBird {
	species_id: number;
	common_name: string;
	verdict: string | null;
	said: 'yes' | 'no' | 'never' | 'unsure';
	dropped: boolean;
}

const get = async (page: Page, path: string) => (await page.request.get(path)).json();
const queueNow = async (page: Page): Promise<Queue> => get(page, '/api/v2/review/queue');
/** A bird's name inside a pattern. */
const rx = (name: string) => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
/** How the pages say how often people near the station report a bird, before its number. */
const REPORTED = '(report it regularly|report it only now and then|hardly ever report it)';

/** Questions about one bird only, made of the station's own: the bird the test is about. */
const only = (page: Page, species_id: number) =>
	page.route('**/api/v2/review/queue*', async (route) => {
		const response = await route.fetch();
		const real = await response.json();
		await route.fulfill({ response, json: { ...real, items: real.items.filter((i: QueueItem) => i.species_id === species_id) } });
	});
/** What has been said of whole birds ("here", "not_here"), by bird. */
const words = async (page: Page): Promise<Record<string, string>> => {
	const birds: AnsweredBird[] = (await get(page, '/api/v2/review/answers')).items;
	return Object.fromEntries(birds.filter((b) => b.verdict).map((b) => [String(b.species_id), b.verdict as string]));
};
/** The answers given since this test began (the station runs on this machine, by the same clock). */
const given = async (page: Page): Promise<number[]> =>
	(await get(page, '/api/v2/reviews?limit=100')).items
		.filter((i: { answer: { answered_utc_ms: number } }) => i.answer.answered_utc_ms >= started)
		.map((i: { answer: { review_id: number } }) => i.answer.review_id);

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
	started = Date.now() - 2000;
	wordsBefore = await words(page);
	othersBefore = (await queueNow(page)).others.map((b) => b.species_id);
});

test.afterEach(async ({ page }) => {
	// Whatever a test left behind: answers it gave, what it said of a whole bird, a bird it left out.
	const headers = { 'X-CSRF-Token': csrf };
	for (let round = 0; round < 5; round++) {
		const fresh = await given(page);
		if (!fresh.length) break;
		for (const id of fresh) await page.request.delete(`/api/v2/reviews/${id}`, { headers });
	}
	for (const id of Object.keys(await words(page))) if (!(id in wordsBefore)) await page.request.delete(`/api/v2/species/${id}/verdict`, { headers });
	const listed = new Set((await queueNow(page)).others.map((b) => b.species_id));
	for (const id of othersBefore) if (!listed.has(id)) await page.request.delete(`/api/v2/review/left-out/${id}`, { headers });
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function fitsAndReads(page: Page, what: string) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	// What has only just come into view is still fading in, and text half faded in reads as too
	// faint: the look is taken once that has ended (what never ends, like a pulse, isn't waited for).
	await page.evaluate(() =>
		Promise.all(
			document
				.getAnimations()
				.filter((a) => Number.isFinite(Number(a.effect?.getComputedTiming().endTime)))
				.map((a) => a.finished.catch(() => undefined))
		)
	);
	await clearOfBars(page); // (no button judged by the sliver of it showing beside a bar's)
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

const tabs = (page: Page) => page.getByRole('navigation', { name: 'Review' });
const card = (page: Page) => page.locator('section.ask');
const question = (page: Page) => card(page).getByRole('heading', { level: 2 });
/** The line that says what the last answer did, with Undo. */
const done = (page: Page) => page.locator('.done');
const undo = (page: Page) => done(page).getByRole('button', { name: 'Undo' });
const yes = (page: Page) => card(page).getByRole('button', { name: /^Yes, I hear it/ });
const no = (page: Page) => card(page).getByRole('button', { name: /^No, another bird/ });
/** Which bird it is, asked after "No, another bird". */
const which = (page: Page) => card(page).getByRole('group', { name: 'Which bird it is' });
/** A no to this recording, by someone who doesn't know what it is instead. */
async function notIt(page: Page) {
	await no(page).click();
	await which(page).getByRole('button', { name: /^I don’t know which/ }).click();
}
const cantTell = (page: Page) => card(page).getByRole('button', { name: /^Can’t tell/ });

test('To check: one question about a bird, with its recording, and its number said in words', async ({ page, isMobile }) => {
	const queue = await queueNow(page);
	test.skip(!queue.items.length, 'no bird is waiting for a check');
	const first = queue.items[0];
	await page.goto('/review');
	await settled(page);

	// The three pages, and how many birds are asked about: the number beside Review in the menu too
	// (on a phone, on "More").
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Review');
	await expect(tabs(page).getByRole('link')).toHaveCount(3);
	await expect(tabs(page).getByRole('link', { name: /To check/ })).toHaveAttribute('aria-current', 'page');
	await expect(tabs(page).getByRole('link', { name: 'Your answers' })).toHaveAttribute('href', '/review/answers');
	await expect(tabs(page).getByRole('link', { name: 'Set aside' })).toHaveAttribute('href', '/review/set-aside');
	await expect(tabs(page).locator(`[aria-label="${queue.total} to check"]`)).toHaveText(String(queue.total));
	await expect(page.locator(isMobile ? `.badge[aria-label="${queue.total} to check in Review"]` : `.badge[aria-label="${queue.total} to check"]`)).toBeVisible();

	// One question: the bird, where it stands, and why it is asked about.
	await expect(card(page)).toHaveCount(1);
	await expect(question(page)).toHaveText(new RegExp(`Do you hear an? ${rx(first.common_name)}\\?`));
	await expect(card(page).locator('.still')).toHaveText('Answer yes even if you also hear other birds or noises.');
	await expect(card(page).locator('.chip')).toHaveText(first.kind === 'new' ? 'Counts already' : first.kind === 'again' ? 'Not counted' : 'Waits for your approval');
	const why = card(page).locator('.why');
	if (first.kind === 'waiting') {
		await expect(why).toContainText('It isn’t counted until you say yes.');
		// What its number meant when it was heard: in words, the number after them.
		if (first.likely_then != null) await expect(why).toContainText(new RegExp(`people near you ${REPORTED} \\(${first.likely_then} on a scale of 0 to 100\\)`));
	}
	if (first.kind === 'new') await expect(why).toContainText('It’s on your list already: your ear only confirms it.');
	await expect(why.getByRole('link', { name: first.sci_name })).toHaveAttribute('href', `/birds/${first.species_id}`);
	// Nowhere on the page does such a number stand by itself.
	const said = (await page.locator('main').innerText()).replace(/\s+/g, ' ');
	expect(
		(said.match(/.{0,40}\d+ on a scale of 0 to 100/g) ?? []).filter((found) => !new RegExp(`${REPORTED} \\(\\d+ on a scale of 0 to 100$`).test(found)),
		'a number on the scale without what it means before it'
	).toEqual([]);
	expect(said, 'and none reads as a count (“31 of 100”)').not.toMatch(/\d+ of 100/);

	// Its recording, when it is from, and which of the bird's recordings it is.
	await expect(card(page).getByRole('button', { name: 'Play this recording' })).toBeEnabled();
	await expect(card(page).locator('.cap')).toContainText('BirdNET: ');
	if (first.recording && first.recording.of > 1) await expect(card(page).locator('.cap')).toContainText(`recording ${first.recording.n} of ${first.recording.of}`);

	// Four answers, each with what it does under it; and, quietly, the last there is.
	await expect(card(page).locator('.answers').getByRole('button')).toHaveText([/^Yes, I hear it/, /^No, another bird/, /^No bird at all/, /^Can’t tell/]);
	const another = !!first.recording && first.recording.n < first.recording.of;
	await expect(yes(page)).toHaveAccessibleDescription(`${first.counts ? 'Confirms it' : first.heard_days > 1 ? `Adds it, with all ${first.heard_days} days` : 'Adds it to your list'}. Wrennie learns the sound`);
	await expect(no(page)).toHaveAccessibleDescription(
		another ? 'Rules out this recording and plays the next' : first.counts ? 'Rules out this recording and takes the bird off your list for now' : 'Rules out this recording and sets the bird aside for now'
	);
	await expect(cantTell(page)).toHaveAccessibleDescription('Nothing changes, and it won’t be asked again');
	await expect(no(page)).toHaveAttribute('aria-expanded', 'false');
	await expect(card(page).getByRole('button', { name: /^Not a wild bird/ })).toBeVisible();
	// What Review no longer has.
	await expect(page.getByText(/Ask me tomorrow|Never count this bird|whole visit/i)).toHaveCount(0);
	// The birds asked about after this one, by name.
	if (queue.items.length > 1) await expect(page.locator('.next').first()).toContainText(`Next: ${queue.items.slice(1).map((i) => i.common_name).join(', ')}`);
	await fitsAndReads(page, 'with a bird to check');
});

test('To check: one press is one answer, and none is taken before the next bird is there', async ({ page, isMobile }) => {
	test.skip(isMobile, 'a phone has no keys to hold');
	const q = await queueNow(page);
	test.skip(q.items.length < 3, 'this station has fewer than three birds to ask about');
	const said: number[] = [];
	await page.route('**/api/v2/reviews', (route) => {
		if (route.request().method() !== 'POST') return route.continue();
		said.push(route.request().postDataJSON().event_id);
		return route.continue();
	});
	await page.goto('/review');
	await expect(question(page)).toContainText(q.items[0].common_name);
	// Y, held down for a second: it used to answer for every bird in the list, none of them heard.
	await page.keyboard.down('y');
	for (let i = 0; i < 20; i++) {
		await page.keyboard.down('y'); // (what a held key sends)
		await page.waitForTimeout(50);
	}
	await page.keyboard.up('y');
	await expect(done(page)).toContainText(q.items[0].common_name);
	await expect(question(page)).not.toContainText(q.items[0].common_name);
	expect(said).toEqual([q.items[0].id]);
	// A second press before the next question has come is no answer to the one before, nor to the next.
	let held: (() => void) | null = null;
	await page.route('**/api/v2/review/queue*', async (route) => {
		await new Promise<void>((go) => (held = go));
		await route.continue();
	});
	const now = (await question(page).textContent()) ?? '';
	await page.keyboard.press('y');
	await expect.poll(() => held !== null).toBe(true);
	await page.keyboard.press('y');
	await page.keyboard.press('b');
	expect(said.length).toBe(2);
	await page.unroute('**/api/v2/review/queue*');
	held!();
	await expect(question(page)).not.toHaveText(now);
	expect(said.length).toBe(2);
});

test('To check: “No, another bird” drops that recording and plays the next; after the last the bird is set aside, and can be asked about again', async ({ page }) => {
	const bird = (await queueNow(page)).items.find((i) => i.kind === 'waiting' && i.recording?.n === 1 && i.recording.of > 1);
	test.skip(!bird, 'no bird waits for a yes with more than one recording to play');
	if (!bird) return;
	const of = bird.recording!.of;
	await only(page, bird.species_id);
	await page.goto('/review');
	await settled(page);
	const caption = card(page).locator('.cap');
	await expect(caption).toContainText(`recording 1 of ${of}`);

	// A no: only that recording is dropped, and the next clearest is played. Undo brings it back.
	await notIt(page);
	await expect(done(page)).toContainText('Marked as another bird. Here is the next clearest recording.');
	await expect(caption).toContainText(`recording 2 of ${of}`);
	await expect(question(page)).toContainText(bird.common_name);
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(caption).toContainText(`recording 1 of ${of}`);

	// A no to each: the bird is set aside for now (it never counted), not blocked.
	for (let n = 1; n <= of; n++) {
		await expect(caption).toContainText(`recording ${n} of ${of}`);
		await notIt(page);
	}
	await expect(done(page)).toContainText(`${bird.common_name} is set aside for now. Wrennie will only ask again if it gets a clearly better recording.`);
	await expect(card(page)).toHaveCount(0);
	expect((await queueNow(page)).items.map((i) => i.species_id), 'the birds still asked about').not.toContain(bird.species_id);
	await page.unroute('**/api/v2/review/queue*');

	// Set aside lists it, apart from what the station set aside itself.
	await page.goto('/review/set-aside');
	await settled(page);
	const dropped = page.locator('section.said-no');
	await expect(dropped.getByRole('heading', { name: 'Set aside after your answers' })).toBeVisible();
	const row = dropped.locator('li.row', { has: page.locator(`a[href="/birds/${bird.species_id}"]`) });
	await expect(row).toContainText(`You said no to ${of} recordings of it`);
	await fitsAndReads(page, 'on Set aside with a bird set aside after its answers');

	// "Ask me again" takes the last of those answers back: the bird is under To check again, with
	// that recording. Undo sets it aside as before.
	await row.getByRole('button', { name: `Ask me again about the ${bird.common_name}` }).click();
	await expect(done(page)).toContainText(`Review asks about the ${bird.common_name} again.`);
	await expect(row).toHaveCount(0);
	expect((await queueNow(page)).items.find((i) => i.species_id === bird.species_id)?.recording, 'the recording asked about again').toEqual({ n: of, of });
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(row).toHaveCount(1);

	// Its answers are a click away: the bird opened in Your answers, each recording with its "Another bird".
	await row.getByRole('link', { name: `Your answers about the ${bird.common_name}` }).click();
	await expect(page).toHaveURL(new RegExp(`/review/answers\\?bird=${bird.species_id}$`));
	const opened = page.locator('li.bird.opened');
	await expect(opened.locator('.bird-row > span.mark')).toHaveText('Not it, set aside');
	const its = opened.locator('ul.answers > li.item');
	await expect(its).toHaveCount(of);
	await expect(its.locator('.verdict')).toHaveText(Array(of).fill('Another bird'));
	// One of them taken back there does the same: the bird is asked about again.
	await its.first().getByRole('button', { name: `Take back the answer about the ${bird.common_name}` }).click();
	await expect(page.locator('.said')).toContainText(`Your answer about the ${bird.common_name} was taken back`);
	await expect(its).toHaveCount(of - 1);
	await expect.poll(async () => (await queueNow(page)).items.some((i) => i.species_id === bird.species_id), { message: 'the bird is asked about again' }).toBe(true);
});

test('To check: a yes adds a bird that waited, with its days; “Can’t tell” changes nothing and isn’t asked again', async ({ page }) => {
	const queue = await queueNow(page);
	const waiting = queue.items.find((i) => i.kind === 'waiting');
	const counted = queue.items.find((i) => i.kind === 'new');
	test.skip(!waiting && !counted, 'no bird is waiting for a check');
	const count = tabs(page).locator('.n');

	if (waiting) {
		await only(page, waiting.species_id);
		await page.goto('/review');
		await settled(page);
		await expect(count).toHaveText(String(queue.total));
		await expect(card(page).locator('.chip')).toHaveText('Waits for your approval');

		// Yes: the bird is on the list, with the days it was heard; one bird fewer to check.
		await yes(page).click();
		await expect(done(page)).toContainText(`${waiting.common_name} is on your list.`);
		await expect(done(page)).toContainText(/All \d+ days it was heard now count\.|The day it was heard now counts\./);
		if (queue.total > 1) await expect(count).toHaveText(String(queue.total - 1));
		else await expect(count).toHaveCount(0);
		// Undo: it waits for a yes again.
		await undo(page).click();
		await expect(done(page)).toHaveCount(0);
		await expect(count).toHaveText(String(queue.total));
		await expect(question(page)).toContainText(waiting.common_name);

		// Can't tell: nothing changes for the bird, and it isn't asked about again.
		await cantTell(page).click();
		await expect(done(page)).toContainText(`${waiting.common_name} isn’t counted. You can still confirm it later.`);
		// (These questions are one bird's only, so none is left: the page says so.)
		await expect(page.getByRole('heading', { name: 'All checked' })).toBeVisible();
		expect((await queueNow(page)).items.map((i) => i.species_id), 'the birds still asked about').not.toContain(waiting.species_id);
		// (Z takes the last answer back, as Undo does.)
		await page.keyboard.press('z');
		await expect(done(page)).toHaveCount(0);
		await expect(question(page)).toContainText(waiting.common_name);
		await page.unroute('**/api/v2/review/queue*');
	}

	if (counted) {
		// A new bird that was likely enough here counts already: a yes only confirms it, and "Can't
		// tell" leaves it counted, as "Identified by BirdNET".
		await only(page, counted.species_id);
		await page.goto('/review');
		await settled(page);
		await expect(card(page).locator('.chip')).toHaveText('Counts already');
		await yes(page).click();
		await expect(done(page)).toContainText(`${counted.common_name}: confirmed by you.`);
		await undo(page).click();
		await expect(done(page)).toHaveCount(0);
		await cantTell(page).click();
		await expect(done(page)).toContainText(`That’s fine. ${counted.common_name} still counts, as “Identified by BirdNET”.`);
		await undo(page).click();
		await expect(done(page)).toHaveCount(0);
		await expect(question(page)).toContainText(counted.common_name);
	}
});

test('To check: “No, another bird” asks which: the bird it sounds like, one from the list, or nobody knows; and not a wild bird', async ({ page }) => {
	const queue = await queueNow(page);
	// (A bird with more than one recording to play, and one it may be mixed up with, where there is one.)
	const bird = queue.items.find((i) => i.like && i.recording && i.recording.n < i.recording.of) ?? queue.items.find((i) => i.recording && i.recording.n < i.recording.of);
	test.skip(!bird, 'no bird to check has a second recording to play');
	if (!bird) return;
	await only(page, bird.species_id);
	await page.goto('/review');
	await settled(page);
	const know = no(page);
	const what = which(page);
	await expect(what).toHaveCount(0);

	if (bird.like) {
		// A bird BirdNET often names at the same moment: said so, with its recording to compare.
		await expect(card(page).locator('.mix')).toContainText('This may be a mix-up.');
		await expect(card(page).locator('.mix')).toContainText(bird.like.common_name);
		if (bird.like.recording?.clip) await expect(card(page).locator('.compare')).toContainText(bird.like.common_name);
	}
	await know.click();
	await expect(know).toHaveAttribute('aria-expanded', 'true');
	await expect(what.getByRole('button')).toHaveText([...(bird.like ? [/^It’s an? /] : []), /^Choose the bird…/, /^I don’t know which/]);
	await fitsAndReads(page, 'with the ways to say which bird it was');

	// Not a wild bird: that recording leaves the counts, and the next is played. Undo.
	await card(page).getByRole('button', { name: /^Not a wild bird/ }).click();
	await expect(done(page)).toContainText('Marked as not a wild bird. Here is the next clearest recording.');
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);

	if (bird.like) {
		// The bird it sounds like, by name: the recording moves to it. Undo.
		await know.click();
		await what.getByRole('button', { name: new RegExp(`^It’s an? ${rx(bird.like.common_name)}`) }).click();
		await expect(done(page)).toContainText(`Moved to ${bird.like.common_name}. Here is the next clearest recording.`);
		await undo(page).click();
		await expect(done(page)).toHaveCount(0);
	}

	// By the keyboard: N asks which, and N again says nobody knows. Undo.
	const first = `recording ${bird.recording!.n} of ${bird.recording!.of}`;
	await expect(card(page).locator('.cap')).toContainText(first);
	await expect(yes(page)).toBeEnabled();
	await page.keyboard.press('n');
	await expect(what).toBeVisible();
	await page.keyboard.press('n');
	await expect(done(page)).toContainText('Marked as another bird.');
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(card(page).locator('.cap')).toContainText(first);
	await expect(yes(page)).toBeEnabled();

	// The list to choose from opens (nothing is chosen here).
	await know.click();
	await what.getByRole('button', { name: /^Choose the bird…/ }).click();
	const picker = page.getByRole('dialog');
	await expect(picker).toContainText('Which bird is it?');
	await page.keyboard.press('Escape');
	await expect(picker).toBeHidden();
	await expect(question(page)).toContainText(bird.common_name);
});

test('To check: a bird with nothing left to play is added or left out by what its owner knows, and either is undone', async ({ page }) => {
	const queue = await queueNow(page);
	test.skip(!queue.others.length, 'no bird waits with nothing to play');
	const bird = queue.others[0];
	await page.goto('/review');
	await settled(page);
	await expect(page.locator('#others-title')).toContainText(/less usual birds? /);
	const row = page.locator('section.panel li.row', { has: page.locator(`a[href="/birds/${bird.species_id}"]`) });
	await expect(row.locator('small')).toContainText(`Heard on ${bird.days === 1 ? '1 day' : `${bird.days} days`}, last on `);

	// "I have this bird": it is on the list, and out of this one. Undo.
	await row.getByRole('button', { name: `I have this bird: ${bird.common_name}` }).click();
	await expect(done(page)).toContainText(`${bird.common_name} is on your list.`);
	await expect(row).toHaveCount(0);
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(row).toHaveCount(1);

	// "Leave it out": it isn't counted, as before, and Review doesn't list it again. Undo.
	await row.getByRole('button', { name: `Leave it out: ${bird.common_name}` }).click();
	await expect(done(page)).toContainText(`${bird.common_name} stays out of your counts. You can still add it from its own page.`);
	await expect(row).toHaveCount(0);
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(row).toHaveCount(1);
	expect((await queueNow(page)).others.map((b) => b.species_id), 'the birds with nothing to play, as before').toEqual(queue.others.map((b) => b.species_id));
});

test('Spot checks: kept apart from the birds to check, at an address of their own', async ({ page }) => {
	const spot = await get(page, '/api/v2/review/spot-checks');
	test.skip(!spot.waiting, 'no spot check is waiting');
	const first: { species_id: number; common_name: string } = spot.items[0];
	await page.goto('/review');
	await settled(page);
	const panel = page.locator('section.spots');
	await expect(panel.getByRole('heading', { name: 'Spot checks' })).toBeVisible();
	await expect(panel).toContainText(spot.waiting === 1 ? 'One detection that already counts' : `${spot.waiting} detections that already count`);
	await panel.getByRole('button', { name: spot.waiting === 1 ? 'Listen to it' : 'Listen to a few' }).click();
	await expect(page).toHaveURL(/\/review\?show=spot$/);

	// A detection that counts already: an answer is about that one recording.
	await expect(card(page).locator('.chip')).toHaveText('Spot check');
	await expect(question(page)).toContainText(first.common_name);
	await expect(card(page).locator('.why')).toContainText('It already counts. Your answer just helps show how often Wrennie is right.');
	await expect(yes(page)).toHaveAccessibleDescription('Keeps it, confirmed by you. Wrennie learns the sound');
	await expect(no(page)).toHaveAccessibleDescription('Removes this recording from your counts');
	await expect(cantTell(page)).toHaveAccessibleDescription('Nothing changes');
	await expect(panel).toHaveCount(0);
	await fitsAndReads(page, 'with a spot check');
	await yes(page).click();
	await expect(done(page)).toContainText(`${first.common_name}: confirmed by you.`);
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(question(page)).toContainText(first.common_name);

	// Back from the bird's page returns to the spot checks, not to the birds to check.
	await card(page).locator('a.latin').click();
	await expect(page).toHaveURL(new RegExp(`/birds/${first.species_id}$`));
	await page.goBack();
	await expect(page).toHaveURL(/\/review\?show=spot$/);
	await expect(card(page).locator('.chip')).toHaveText('Spot check');
	await page.getByRole('button', { name: 'Back to the birds to check' }).click();
	await expect(page).toHaveURL(/\/review$/);
	await expect(panel).toBeVisible();
});

test('Your answers: bird by bird; a bird opened to its recordings, an answer changed and taken back', async ({ page }) => {
	// An answer of the test's own to change: a yes to a detection that counts already.
	const spot = await get(page, '/api/v2/review/spot-checks');
	test.skip(!spot.items.length, 'no detection to give an answer about');
	const item: { id: number; species_id: number; common_name: string } = spot.items[0];
	const answered = await page.request.post('/api/v2/reviews', { data: { event_id: item.id, verdict: 'yes' }, headers: { 'X-CSRF-Token': csrf } });
	expect(answered.ok(), 'answering about a detection').toBeTruthy();
	const birds: AnsweredBird[] = (await get(page, '/api/v2/review/answers')).items;
	const confirmed = birds.filter((b) => b.said === 'yes').length;
	const notIt = birds.filter((b) => b.said === 'no' || b.said === 'never').length;

	await page.goto('/review/answers');
	await settled(page);
	await expect(tabs(page).getByRole('link', { name: 'Your answers' })).toHaveAttribute('aria-current', 'page');
	const rows = page.locator('li.bird');
	await expect(rows).toHaveCount(birds.length);

	// Which answers show: all, those that came to a yes, those that came to a no. Kept in the address.
	const pills = page.getByRole('group', { name: 'Which answers' });
	await expect(pills.getByRole('button', { name: /^All/ })).toHaveAttribute('aria-pressed', 'true');
	await expect(pills.getByRole('button', { name: /^All/ })).toContainText(String(birds.length));
	await pills.getByRole('button', { name: /^Confirmed/ }).click();
	await expect(page).toHaveURL(/\/review\/answers\?show=yes$/);
	await expect(rows).toHaveCount(confirmed);
	await pills.getByRole('button', { name: /^Not it/ }).click();
	await expect(page).toHaveURL(/\/review\/answers\?show=no$/);
	await expect(rows).toHaveCount(notIt);
	if (!notIt) await expect(page.locator('section.none')).toHaveText('No answers of that kind.');
	await pills.getByRole('button', { name: /^All/ }).click();
	await expect(page).toHaveURL(/\/review\/answers$/);

	// A bird's line: its name (the way to its page), what its recordings came to, and "Change".
	const row = page.locator('li.bird', { has: page.locator(`.bird-row a[href="/birds/${item.species_id}"]`) });
	await expect(row.locator('.bird-row small')).toContainText(/\d+ recordings? confirmed/);
	await expect(row.locator('.bird-row > span.mark')).toHaveText('Confirmed');
	await fitsAndReads(page, 'on Your answers');
	await row.getByRole('button', { name: `Change your answers about the ${item.common_name}` }).click();
	await expect(page).toHaveURL(new RegExp(`/review/answers\\?bird=${item.species_id}$`));
	await expect(row).toHaveClass(/opened/);

	// Opened: each of its recordings with what was said of it, the latest first (the test's own).
	const its = row.locator('ul.answers > li.item');
	const mine = its.filter({ has: page.locator(`a[href="/detections/${item.id}"]`) });
	await expect(mine).toHaveCount(1);
	const all: unknown[] = (await get(page, `/api/v2/reviews?species_id=${item.species_id}&limit=50`)).items;
	await expect(its).toHaveCount(all.length);
	await expect(its.first().locator('a.name')).toHaveAttribute('href', `/detections/${item.id}`);
	await expect(mine.locator('.verdict')).toHaveText('Confirmed');
	await expect(mine.getByRole('button', { name: /^Play / })).toBeVisible();

	// Changed: the recording opens to listen again, with the answers, and another is given.
	await mine.getByRole('button', { name: 'Change', exact: true }).click();
	await expect(mine.getByRole('button', { name: /^Yes, I hear it/ })).toBeVisible();
	await fitsAndReads(page, 'on Your answers with an answer being changed');
	await mine.getByRole('button', { name: /^No, another bird/ }).click();
	await mine.getByRole('button', { name: /^I don’t know which/ }).click();
	await expect(page.locator('.said')).toContainText(/Changed\. That recording (is no longer|still isn’t) counted\./);
	await expect(mine.locator('.verdict')).toHaveText('Another bird');
	await expect(its).toHaveCount(all.length);

	// Taken back: nothing is said of that recording any more.
	await mine.getByRole('button', { name: `Take back the answer about the ${item.common_name}` }).click();
	await expect(page.locator('.said')).toContainText(`Your answer about the ${item.common_name} was taken back`);
	await expect(mine).toHaveCount(0);
	await expect(its).toHaveCount(all.length - 1);

	// Back from the bird's own page returns to the answers as they were left: that bird, opened.
	if (all.length > 1) {
		await row.locator('.bird-row a.bird-name').click();
		await expect(page).toHaveURL(new RegExp(`/birds/${item.species_id}$`));
		await page.goBack();
		await expect(page).toHaveURL(new RegExp(`/review/answers\\?bird=${item.species_id}$`));
		await expect(page.locator('li.bird.opened')).toHaveCount(1);
	}
});

test('Set aside: what the station set aside as unlikely, said in words; “It was here” counts a bird, and is undone', async ({ page }) => {
	const aside = await get(page, '/api/v2/review/aside');
	test.skip(!aside.items.length, 'nothing is set aside');
	const bird: { species_id: number; common_name: string; likely_then: number; play: number | null } = aside.items[0];
	await page.goto('/review/set-aside');
	await settled(page);
	await expect(tabs(page).getByRole('link', { name: 'Set aside' })).toHaveAttribute('aria-current', 'page');
	await expect(page.locator('.lede')).toHaveText(`Heard in the last ${aside.days} days, but unlikely here right now. There’s nothing you have to do.`);

	const list = page.getByRole('region', { name: 'Set aside as unlikely here' });
	await expect(list.locator('li.row')).toHaveCount(aside.items.length);
	const row = list.locator('li.row', { has: page.locator(`a[href="/birds/${bird.species_id}"]`) });
	// When it was heard, and what its number meant then: in words, the number after them.
	await expect(row.locator('small')).toHaveText(new RegExp(`Heard (once|twice|\\d+ times), .+, when people near you ${REPORTED} \\(${bird.likely_then} on a scale of 0 to 100\\)`));
	if (bird.play) await expect(row.getByRole('button', { name: `Play the clearest recording of the ${bird.common_name}` })).toBeVisible();
	await expect(page.locator('main .foot')).toContainText(`If you did see one of these, press “It was here” and it will count, now and for the next ${aside.season_days} days.`);
	// Where the line is drawn is a setting, for whoever may change it.
	const setting = page.locator('main .foot a');
	if (await setting.count()) await expect(setting).toHaveAttribute('href', '/station/settings/detection#which-birds-count');
	await fitsAndReads(page, 'on Set aside');

	// "It was here": the bird counts, and is no longer set aside. Undo sets it aside again.
	await row.getByRole('button', { name: `It was here: ${bird.common_name}` }).click();
	await expect(done(page)).toContainText(`${bird.common_name}: counted. It can count for the next ${aside.season_days} days.`);
	await expect(row).toHaveCount(0);
	await undo(page).click();
	await expect(done(page)).toHaveCount(0);
	await expect(row).toHaveCount(1);
	await expect(list.locator('li.row')).toHaveCount(aside.items.length);
});

test('the old addresses lead to the new pages', async ({ page }) => {
	// "Everything waiting" is Set aside now; "Your list" is the Birds page's "Identified by BirdNET".
	await page.goto('/review/waiting');
	await expect(page).toHaveURL(/\/review\/set-aside$/);
	await expect(tabs(page).getByRole('link', { name: 'Set aside' })).toHaveAttribute('aria-current', 'page');
	await page.goto('/review/list');
	await expect(page).toHaveURL(/\/birds\?show=unconfirmed$/);
});

test('To check: a whole question shows in an ordinary laptop’s window, and the next comes whole into view', async ({ page, isMobile }) => {
	test.skip(isMobile, 'on a phone a question is longer than the screen, and the page is scrolled');
	const queue = await queueNow(page);
	test.skip(queue.items.length < 2, 'two birds to check are needed');

	// As the page opens: the window an ordinary laptop gives a browser (a 1080p screen at 125%, with
	// and without the room a scrollbar takes), and a taller one. The question fits the window; with
	// no second recording to compare it shows whole without the page being touched.
	for (const [width, height] of [
		[1536, 734],
		[1521, 734],
		[1440, 900]
	]) {
		await page.setViewportSize({ width, height });
		await page.goto('/review');
		await settled(page);
		const box = (await card(page).boundingBox())!;
		expect(box.height, `the first question in a window of ${width} by ${height}`).toBeLessThanOrEqual(height - 24);
		if (!queue.items[0].like) expect(box.y + box.height, `the foot of the first question in a window of ${width} by ${height}`).toBeLessThanOrEqual(height);
	}

	// Each question that follows is brought whole into view, taller than the last or not (one may
	// have a recording to compare, and the line that says what the last answer did moves it down).
	// ("Can't tell" changes nothing for a bird, and is taken back after the test.)
	const height = 734;
	await page.setViewportSize({ width: 1536, height });
	await page.goto('/review');
	await settled(page);
	for (let n = 0; n < queue.items.length; n++) {
		await expect(question(page)).toContainText(queue.items[n].common_name);
		await expect
			.poll(
				async () => {
					const box = (await card(page).boundingBox())!;
					return box.height <= height - 24 && box.y >= 0 && box.y + box.height <= height ? 'whole' : `from ${Math.round(box.y)} to ${Math.round(box.y + box.height)} (${Math.round(box.height)} tall)`;
				},
				{ message: `question ${n + 1} in a window ${height} px high` }
			)
			.toBe('whole');
		// Every answer's name is on one line, and all of it shows.
		const answers = await card(page)
			.locator('.review-answer .ans')
			.evaluateAll((all) => all.map((b) => ({ name: b.textContent?.trim() ?? '', tall: b.getBoundingClientRect().height, cut: b.scrollWidth > b.clientWidth + 1 })));
		expect(answers.length, 'yes, not in this one, not a bird, can’t tell').toBe(4);
		expect(answers.filter((b) => b.tall > 52 || b.cut).map((b) => b.name), `answers whose names wrap or are cut off at question ${n + 1}`).toEqual([]);
		await cantTell(page).click();
		await expect(done(page)).toContainText('That’s fine.');
	}
	// Nothing left to ask: the page says so, and the number beside Review is gone.
	if (queue.total === queue.items.length) {
		await expect(page.getByRole('heading', { name: 'All checked' })).toBeVisible();
		await expect(page.getByText('You’re all caught up. Wrennie will ask when it hears a bird that’s new here or less usual for the time of year.')).toBeVisible();
		await expect(tabs(page).locator('.n')).toHaveCount(0);
		await fitsAndReads(page, 'with every bird checked');
	}
});
