import AxeBuilder from '@axe-core/playwright';
import { expect, test, type Page } from '@playwright/test';
import { clearOfBars } from './bars';

// The sound check: recordings that might not be a bird are labelled, and nothing more. The demo has
// made-up labels, so marking a recording, its page and the Recordings list are looked at there, and
// every answer is taken back. Turning it on, a run and what goes wrong are made up here:
// nothing of them is asked of the demo.

const DEMO = { name: process.env.WRENNIE_USER ?? 'demo', password: process.env.WRENNIE_PASSWORD ?? 'maple-lane' };

let csrf = '';

test.beforeEach(async ({ page }) => {
	const answer = await page.request.post('/api/v2/auth/login', { data: DEMO });
	expect(answer.ok(), 'signing in to the demo station').toBeTruthy();
	csrf = (await answer.json()).csrf;
});

async function settled(page: Page) {
	await page.waitForLoadState('networkidle', { timeout: 20_000 }).catch(() => {});
	await page.waitForTimeout(300);
}

async function fitsAndReads(page: Page, what: string) {
	const wide = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
	expect(wide, `nothing runs off the side ${what}`).toBeLessThanOrEqual(1);
	await clearOfBars(page);
	const axe = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa', 'wcag22aa']).analyze();
	expect(
		axe.violations.filter((v) => v.impact === 'serious' || v.impact === 'critical').map((v) => `${v.id}: ${v.nodes[0]?.target.join(' ')}`),
		`accessibility ${what}`
	).toEqual([]);
}

const get = async (page: Page, path: string) => (await page.request.get(path)).json();
const marking = (page: Page) => page.getByRole('region', { name: 'Listen, and say what it is' });

test('Sound check: marking recordings by ear, one at a time, each answer taken back', async ({ page, isMobile }) => {
	const before = await get(page, '/api/v2/sound-check');
	const first = (await get(page, '/api/v2/sound-check/next')).item;
	test.skip(!before.checked || !first, 'nothing has been checked here');
	await page.goto('/station');
	await settled(page);
	await page.getByRole('link', { name: 'Sound check' }).click();
	await expect(page).toHaveURL(/\/station\/sound-check$/);
	await settled(page);
	await expect(page.getByRole('heading', { level: 1 })).toHaveText('Sound check');
	await expect(page.locator('.lede')).toContainText('These are only labels, so your counts don’t change.');
	const card = marking(page);
	const question = card.getByRole('heading', { level: 3 });
	const marked = card.locator('.n-of');
	await expect(question).toContainText(first.common_name);
	const n = Number((await marked.textContent())!.split(' ')[0]);
	await expect(marked).toHaveText(`${n} of 150 marked`);
	// (What the check thinks is for after the answer: it isn't to be heard with.)
	await expect(card).not.toContainText(/The check|might not be/i);
	await expect(card.getByRole('group', { name: 'What it is' }).getByRole('button')).toHaveText([/^Yes, I hear it/, /^No, another bird/, /^No bird at all/, /^Can’t tell/]);
	await expect(question).toHaveText(/^Do you hear an? .+\?$/);
	await expect(card.locator('.still')).toHaveText('Answer yes even if you also hear other birds or noises.');
	// On an ordinary laptop the recording and its answers show whole on opening.
	if (!isMobile) {
		await page.setViewportSize({ width: 1536, height: 734 });
		const box = (await card.getByRole('group', { name: 'What it is' }).boundingBox())!;
		expect(box.y + box.height, 'the answers, on opening').toBeLessThanOrEqual(734);
	}
	await fitsAndReads(page, 'on the sound check');

	// No bird at all: said, what the check had thought is told, and another is played. Undo brings it back.
	await card.getByRole('button', { name: /^No bird at all/ }).click();
	await expect(card.locator('.done')).toContainText(first.check?.label ? 'No bird at all. The check got this one right' : 'No bird at all. The check missed this one. It will learn from your answer.');
	await expect(marked).toHaveText(`${n + 1} of 150 marked`);
	const second = (await get(page, '/api/v2/sound-check/next')).item;
	expect(second.id).not.toBe(first.id);
	await expect(question).toContainText(second.common_name);
	const does = page.getByRole('region', { name: 'How well the labels match your answers' });
	await expect(does.locator('.fig').first()).toContainText('of 1');
	await expect(does.getByRole('link', { name: 'Download the results' })).toHaveAttribute('href', '/api/v2/sound-check/results.csv');
	await fitsAndReads(page, 'with a recording marked');
	await card.getByRole('button', { name: 'Undo' }).click();
	await expect(question).toContainText(first.common_name);
	await expect(marked).toHaveText(`${n} of 150 marked`);

	// Another bird: the ones BirdNET heard beside it are a click away; or nobody knows which.
	await card.getByRole('button', { name: /^No, another bird/ }).click();
	const which = card.getByRole('group', { name: 'Which bird it is' });
	await expect(which.getByRole('button')).toHaveText([...first.others.map((o: { common_name: string }) => o.common_name), first.others.length ? 'A different one…' : 'Choose the bird…', /^I don’t know which/]);
	await which.getByRole('button', { name: /^I don’t know which/ }).click();
	await expect(card.locator('.done')).toContainText('Another bird.');
	expect((await get(page, '/api/v2/reviews?said=other_bird')).items.map((i: { id: number }) => i.id)).toEqual([first.id]);
	await card.getByRole('button', { name: 'Undo' }).click();
	await expect(question).toContainText(first.common_name);
	if (first.others.length) {
		await card.getByRole('button', { name: /^No, another bird/ }).click();
		await which.getByRole('button').first().click();
		await expect(card.locator('.done')).toContainText(`Moved to ${first.others[0].common_name}.`);
		await card.getByRole('button', { name: 'Undo' }).click();
		await expect(question).toContainText(first.common_name);
	}
	// The keyboard answers too; and Z, pressed while an answer is still being saved, isn't lost.
	await page.route('**/api/v2/sound-check/results', async (route) => {
		await new Promise((done) => setTimeout(done, 900));
		await route.continue();
	});
	await page.keyboard.press('c');
	await expect(card.locator('.done')).toContainText('That’s fine. Nothing changes.');
	await page.keyboard.press('z');
	// (Asked of the station until it is so: the page still shows the question and the number from before
	// the answer for a moment, on a slow computer for longer than it takes to get here.)
	await expect.poll(async () => (await get(page, '/api/v2/sound-check')).left, { message: 'every answer was taken back', timeout: 15_000 }).toBe(before.left);
	await page.unroute('**/api/v2/sound-check/results');
	await expect(question).toContainText(first.common_name);
	await expect(marked).toHaveText(`${n} of 150 marked`);
});

test('Sound check: its labels on Recordings and on a detection’s page, which still counts', async ({ page }) => {
	const listed = await get(page, '/api/v2/recordings?answer=not_bird');
	test.skip(!listed.sound_check || !listed.items.length, 'nothing is labelled here');
	await page.goto('/recordings');
	await settled(page);
	const pill = page.getByRole('button', { name: 'Might not be a bird' });
	await pill.click();
	await expect(page).toHaveURL(/answer=not_bird/);
	await expect(pill).toHaveAttribute('aria-pressed', 'true');
	const rows = page.locator('li.rec');
	await expect(rows).toHaveCount(listed.items.length);
	await expect(rows.first()).toContainText(`Sounds like ${listed.items[0].might_not.sounds_like}`);
	// What the label means is said where they are listed, and only there.
	const means = page.locator('.labels-say');
	await expect(means).toContainText('If you hear the bird in one, open it and say yes. Wrennie learns from that too.');
	await expect(means.getByRole('link', { name: 'How the labels learn' })).toHaveAttribute('href', '/station/sound-check#learn');
	await fitsAndReads(page, 'with the labelled recordings listed');
	await page.getByRole('button', { name: 'Counted', exact: true }).click();
	await expect(means).toHaveCount(0);

	const one = listed.items.find((i: { status: string }) => i.status === 'confirmed') ?? listed.items[0];
	await page.goto(`/detections/${one.id}`);
	await settled(page);
	await expect(page.locator('.head').getByText('Might not be a bird')).toBeVisible();
	const doubt = page.locator('.doubt');
	await expect(doubt.getByRole('heading')).toHaveText('Why it might not be a bird');
	await expect(doubt).toContainText(`BirdNET is surer of ${one.might_not.sounds_like} than of the bird`);
	await expect(doubt).toContainText('If you do hear the bird, say yes. Wrennie learns from it.');
	await expect(doubt).toContainText('This is only a label. Your counts stay the same.');
	if (one.status === 'confirmed') await expect(page.locator('.head').getByText('Counted')).toBeVisible();
	await fitsAndReads(page, 'on a detection that might not be a bird');
	// Its owner's word ends the doubt, and Undo brings it back.
	await page.getByRole('button', { name: 'No bird at all', exact: true }).click();
	const answered = page.locator('section.ask');
	await expect(answered).toContainText('You heard no bird at all');
	await expect(answered).toContainText('It isn’t counted.');
	await expect(doubt).toHaveCount(0);
	await answered.getByRole('button', { name: 'Undo' }).click();
	await expect(doubt).toBeVisible();
	// So does a yes, which says what it is good for.
	await page.getByRole('button', { name: 'Yes, I hear it', exact: true }).click();
	await expect(answered).toContainText('Confirmed, so it counts. The “Might not be a bird” label is gone, and Wrennie will learn from your answer.');
	await expect(doubt).toHaveCount(0);
	await answered.getByRole('button', { name: 'Undo' }).click();
	await expect(doubt).toBeVisible();
});

test('Why a label is there: what it sounds like, and that a yes teaches as much as a no', async ({ page }) => {
	// A bird that was only ever "No bird at all", as a station's owls came to be: made up
	// in what the pages are told, on two of the demo's own detections.
	const { items } = await get(page, '/api/v2/recordings?limit=40');
	const open = items.filter((i: { status: string }) => i.status === 'confirmed');
	const [one, like] = open;
	const detail = await get(page, `/api/v2/detections/${one.id}`);
	let real = 0;
	await page.route(`**/api/v2/detections/${one.id}`, (route) =>
		route.fulfill({
			json: {
				...detail,
				sound_check: {
					label: true, sounds_like: null, real, bird: 0.7,
					reasons: [{ part: 'alike', score: null, to: like.id, like: { id: like.id, sci_name: like.sci_name, common_name: like.common_name, local_date: like.local_date, start_utc_ms: like.start_utc_ms } }]
				}
			}
		})
	);
	await page.goto(`/detections/${one.id}`);
	await settled(page);
	const doubt = page.locator('.doubt');
	await expect(doubt).toContainText('This sounds more like recordings marked “No bird at all” than ones marked “Yes”.');
	await expect(doubt.getByRole('link', { name: /^The closest one: / })).toHaveAttribute('href', `/detections/${like.id}`);
	await expect(doubt).toContainText(`No ${one.common_name} has been marked “Yes” yet, so there’s no real one to compare it with. If you hear one here, say yes. Wrennie learns from it.`);
	await fitsAndReads(page, 'on a detection like ones marked no bird at all');
	real = 3;
	await page.reload();
	await settled(page);
	await expect(doubt).toContainText('If you do hear the bird, say yes. Wrennie learns from it.');
	await expect(doubt).not.toContainText('no real one to compare');

	// The page of the sound check says how both answers teach it, and which birds have no yes.
	const results = await get(page, '/api/v2/sound-check/results');
	let without = [{ species_id: one.species_id, sci_name: one.sci_name, common_name: one.common_name, noes: 7 }];
	let learning = true;
	await page.route('**/api/v2/sound-check/results', (route) => route.fulfill({ json: { ...results, birds: 3, noises: 2, learning, without_a_yes: without } }));
	await page.goto('/station/sound-check#learn');
	await settled(page);
	const learn = page.getByRole('region', { name: 'How the labels learn' });
	await expect(learn.locator('.kind')).toHaveText([/Yes, I hear it\s*teaches what real birds sound like here\./, /No bird at all\s*teaches what your wind, gate or dog sounds like\./]);
	await expect(learn).toContainText('That’s why a yes matters as much as a no.');
	await expect(learn).toContainText('This only improves the labels. It doesn’t change BirdNET or what it detects.');
	await expect(learn).not.toContainText('It starts at');
	await expect(learn.getByRole('listitem')).toHaveCount(1);
	await expect(learn.getByRole('listitem')).toContainText('“No bird at all” 7 times');
	await expect(learn.getByRole('link', { name: `Look for a real ${one.common_name}` })).toHaveAttribute('href', `/recordings?bird=${one.species_id}&sort=clearest`);
	await fitsAndReads(page, 'with how the labels learn');
	without = [];
	learning = false;
	await page.reload();
	await settled(page);
	await expect(learn).toContainText('It starts once you have 5 of each. So far, you have 3 with a bird and 2 without.');
	await expect(learn.getByRole('listitem')).toHaveCount(0);
});

test('Review: “No bird at all” drops a recording as a no does, and says so in Your answers', async ({ page }) => {
	const queue = await get(page, '/api/v2/review/queue');
	const bird = queue.items[0];
	test.skip(!bird, 'no bird is waiting for a check');
	await page.goto('/review');
	await settled(page);
	const card = page.locator('section.ask');
	const button = card.getByRole('button', { name: /^No bird at all/ });
	await expect(button).toHaveAccessibleDescription('A dog, a gate or the wind. Wrennie learns the sound');
	await button.click();
	await expect(page.locator('.done')).toBeVisible();
	const answer = (await get(page, `/api/v2/reviews?species_id=${bird.species_id}`)).items[0];
	expect([answer.id, answer.answer.said]).toEqual([bird.id, 'not_bird']);
	await page.goto(`/review/answers?bird=${bird.species_id}`);
	await settled(page);
	await expect(page.locator('li.bird.opened ul.answers > li.item').first().locator('.verdict')).toHaveText('No bird at all');
	// Taken back for good: the demo is as it was.
	await page.request.delete(`/api/v2/reviews/${answer.answer.review_id}`, { headers: { 'X-CSRF-Token': csrf } });
	expect((await get(page, '/api/v2/review/queue')).items[0].id).toBe(bird.id);
});

test('Sound check: turning it on, a run, what went wrong, and turning it off again', async ({ page }) => {
	const state = {
		available: true,
		why: null as string | null,
		on: false,
		running: null as object | null,
		waiting: 0,
		asked: false,
		error: null as string | null,
		took: { birdnet_s: null, birdnet_mb: null, at_utc_ms: null } as Record<string, number | null>,
		checked: 0,
		labelled: 0,
		labelled_counting: 0,
		wanted: 150,
		left: 0
	};
	const turned: boolean[] = [];
	await page.route('**/api/v2/sound-check', (route) => {
		if (route.request().method() === 'POST') {
			const on = route.request().postDataJSON().on;
			turned.push(on);
			state.on = on;
			if (on) Object.assign(state, { waiting: 160, asked: true });
		}
		return route.fulfill({ json: state });
	});
	await page.route('**/api/v2/sound-check/results', (route) =>
		route.fulfill({
			json: {
				marked: 0, birds: 0, noises: 0, unsure: 0, wanted: 150, learning: false, learn_from: 5,
				parts: Object.fromEntries(['birdnet', 'alike', 'together'].map((k) => [k, { caught: 0, lost: 0 }])),
				lost: [], missed: [], without_a_yes: []
			}
		})
	);
	await page.route('**/api/v2/sound-check/next*', (route) => route.fulfill({ json: { item: null, left: 0 } }));
	await page.goto('/station/sound-check');
	await settled(page);
	// Off: what it is, and that the first check is long. Nothing is downloaded for it.
	const off = page.getByRole('region', { name: 'Two ways to tell a bird from a dog or a gate' });
	await expect(off.getByRole('listitem')).toHaveCount(2);
	await expect(off).toContainText('can take hours. The station keeps listening while it runs.');
	await expect(page.locator('main')).not.toContainText(/download|perch/i);
	await fitsAndReads(page, 'with the sound check off');
	const going = (name: string) => page.getByRole('region', { name });
	const state_ = page.locator('section.state');
	await off.getByRole('button', { name: 'Turn on' }).click();
	expect(turned).toEqual([true]);
	await expect(going('Starting…').getByRole('button')).toHaveText(['Turn off']);
	state.asked = false;

	// The last check ended early: why, and a way to go on at once. What went wrong is no
	// longer said once another check is on its way.
	const now = Date.now();
	Object.assign(state, { waiting: 120, checked: 40, error: 'The station’s memory card or disk was too busy to save more.' });
	await expect(state_.getByRole('alert')).toHaveText('The last check stopped. The station’s memory card or disk was too busy to save more.', { timeout: 10_000 });
	await fitsAndReads(page, 'after a check that ended early');
	await page.route('**/api/v2/sound-check/now', (route) => {
		state.asked = true;
		return route.fulfill({ status: 202, json: state });
	});
	await state_.getByRole('button', { name: 'Check now' }).click();
	await expect(going('Starting…')).toBeVisible();
	await expect(state_.getByRole('alert')).toHaveCount(0);
	await expect(state_.getByRole('button', { name: 'Check now' })).toHaveCount(0);
	state.asked = false;
	state.error = null;

	// A run under way.
	Object.assign(state, { running: { done: 40, total: 160, started_utc_ms: now - 120_000, updated_utc_ms: now }, waiting: 120, checked: 40, labelled: 6 });
	await expect(going('Checking recordings')).toContainText('40 of 160, about 6 minutes left. The station keeps listening');
	await expect(page.locator('.so-far')).toContainText('40 recordings checked');
	await expect(page.locator('.so-far').getByRole('link', { name: '6 might not be birds' })).toHaveAttribute('href', '/recordings?answer=not_bird');
	// Done, with what it took.
	Object.assign(state, { running: null, waiting: 0, checked: 160, took: { birdnet_s: 1.42, birdnet_mb: 610, at_utc_ms: now } });
	await expect(going('Every recording is checked')).toContainText('Time for each recording: 1.4 s. Most memory used: 610 MB.');
	await expect(state_.getByRole('alert')).toHaveCount(0);
	await fitsAndReads(page, 'with every recording checked');

	// Off again.
	await state_.getByRole('button', { name: 'Turn off' }).click();
	await expect(off.getByRole('button', { name: 'Turn on' })).toBeVisible();
	expect(turned).toEqual([true, false]);

	// Where it can't be done, the page says why.
	Object.assign(state, { available: false, why: 'The BirdNET model hasn’t been downloaded yet. Once it has, come back here.' });
	await page.reload();
	await settled(page);
	await expect(off.getByRole('note')).toHaveText(state.why!);
	await expect(off.getByRole('button')).toHaveCount(0);
});
