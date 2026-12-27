<script lang="ts">
	/**
	 * "At your station": where one bird stands here, and everything its owner decides about it, in
	 * one box on its page. Whether it counts and why; whether a person has confirmed it, with "Yes, I
	 * have this bird" and its Undo; how likely it is here through the year; its alerts; the score it
	 * counts from; leaving it out altogether; and deleting its recordings.
	 *
	 * "Yes, I have this bird" and "Never count this bird" are the owner's word on the whole bird
	 * (POST/DELETE /species/{id}/verdict): each is applied to everything heard of it at once and
	 * taken back the same way. Leaving a bird out lives only here. The score and deleting are an
	 * admin's; anyone else who may see the station's workings reads how it stands.
	 */
	import { tick } from 'svelte';
	import ConfirmDialog from './ConfirmDialog.svelte';
	import Icon from './Icon.svelte';
	import { api, ApiError, type AlertMode, type SpeciesDetail, type Verdict } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { bytes, fixed, plural } from '$lib/format';
	import { oldApp } from '$lib/oldapp';
	import { onScale } from '$lib/review';
	import { station } from '$lib/station.svelte';
	import { aBird } from '$lib/text';
	import { tips } from '$lib/tip';

	let {
		d,
		onchanged
	}: {
		d: SpeciesDetail;
		/** Something about the bird changed: read it again. */
		onchanged: () => Promise<void> | void;
	} = $props();

	const member = $derived(auth.can('member'));
	const admin = $derived(auth.can('admin'));
	const name = $derived(d.species.common_name);
	const id = $derived(d.species.species_id);
	const s = $derived(d.stats);
	const old = $derived(oldApp());

	let busy = $state(false);
	let box = $state<HTMLElement>();
	// What the last thing pressed did, said under the bird's standing, with its Undo where it has one.
	let said = $state<{ ok: boolean; text: string; undo?: () => Promise<void> } | null>(null);
	// The owner's word before "Never count this bird", so that "Count this bird again" gives it back.
	let before = $state<Verdict | null>(null);

	// A different bird: nothing said about the last one carries over.
	let shown = 0;
	$effect(() => {
		if (id === shown) return;
		shown = id;
		said = null;
		before = null;
	});

	// ---- where it stands ---------------------------------------------------------------------------

	const standing = $derived.by((): { word: string; text: string } => {
		switch (s.standing) {
			case 'never':
				return { word: 'Left out', text: 'You asked Wrennie never to count this bird.' };
			case 'counts':
				return { word: 'Counts', text: `${plural(s.events, 'detection')} on ${plural(s.days_heard, 'day')}.` };
			case 'waits':
				return {
					word: 'Waits for your approval',
					text: `Heard on ${plural(s.waits_days, 'day')} when it was less usual here.${member ? ` If you say yes, ${s.waits_days === 1 ? 'that day counts' : 'all of them count'}.` : ''}`
				};
			case 'aside':
				return { word: 'Set aside', text: 'Not counted, because it was unlikely here when it was heard.' };
			case 'dropped':
				return { word: 'Set aside', text: 'Not counted, because you said no to its recordings in Review.' };
			case 'under':
				return { word: 'Not counted', text: `Its detections scored below ${fixed(d.own_score?.score ?? 0, 2)}, the minimum score set for this bird.` };
			default:
				if (!s.detections)
					return {
						word: 'Not heard here yet',
						text:
							s.verdict === 'here'
								? 'You said you have this bird. It will count the first time the station hears it clearly.'
								: d.station.never_expected
									? 'Nothing on this page comes from your station.'
									: 'Nothing on this page comes from your station yet. It fills in once the bird is heard.'
					};
				return s.verdict === 'here'
					? { word: 'Not counted yet', text: 'You said you have this bird, but it has only been heard faintly. Its next clear detection will count.' }
					: { word: 'Not counted yet', text: `Heard on ${plural(s.faint_days, 'day')}, but never clearly enough to count.` };
		}
	});

	// A rule of its own, set in Settings → Detection: said here because it changes what the station hears of it.
	const rule = $derived.by(() => {
		const r = d.prefs.rule;
		if (r === 'never') return `The station doesn’t listen for the ${name}, so it isn’t detected or recorded.`;
		if (d.station.listening_only && r !== 'only')
			return `The station is only listening for ${plural(d.station.listening_only, 'other bird')} right now, so the ${name} isn’t being detected.`;
		if (r === 'only')
			return d.station.listening_only === 1
				? 'This is the only bird the station is listening for right now. Every other bird is ignored.'
				: `This is one of the ${plural(d.station.listening_only, 'bird')} the station is listening for right now. Every other bird is ignored.`;
		if (r === 'always') return 'This bird is set to always count, even when it’s unlikely here.';
		if (d.station.never_expected)
			return `The station doesn’t listen for the ${name}, because BirdNET’s location model never expects it within about 1,500 miles (2,400 km) of you.${member ? ' If you do have it, say so and the station will start listening for it.' : ''}`;
		return null;
	});

	// A bird the BirdNET model may be naming in place of another says so, until someone has confirmed it.
	const alike = $derived.by(() => {
		if (!d.like || s.confirmed || s.standing === 'never') return null;
		return { ...d.like, often: d.like.times >= 10 ? 'Nearly every time' : `${d.like.times} times in 10` };
	});

	// ---- how likely it is here ---------------------------------------------------------------------

	const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
	const likely = $derived.by(() => {
		const k = d.likely;
		if (!k) return null;
		// Where the station draws its lines. (A station that always asks about a new bird has no first
		// line of its own: the usual one still says what "likely" means.)
		const counts = k.counts_from >= 100 ? 50 : k.counts_from;
		const band = (v: number) => (v >= counts ? 'likely' : v >= k.aside_under ? 'possible' : 'unlikely');
		const words = { likely: 'Likely here', possible: 'Possible here', unlikely: 'Unlikely here' };
		// The year's 48 weeks, two at a time: early and late in each month.
		const halves = Array.from({ length: 24 }, (_, i) => Math.floor(((k.year[i * 2] ?? 0) + (k.year[i * 2 + 1] ?? 0)) / 2));
		const current = Math.floor((k.week - 1) / 2);
		const lines =
			(k.counts_from >= 100 ? 'A new bird always waits for your approval.' : `From ${k.counts_from} up, a new bird counts automatically.`) +
			(k.aside_under > 0 ? ` Under ${k.aside_under}, it’s set aside.` : '');
		return {
			now: k.now,
			word: `${words[band(k.now)]} now`,
			line: k.counts_from < 100 ? k.counts_from : null,
			lines,
			bars: halves.map((v, i) => ({
				v,
				band: band(v),
				now: i === current,
				said: `${i % 2 ? 'Late' : 'Early'} ${MONTHS[i >> 1]}${i === current ? ' (now)' : ''}\n${words[band(v)]}: ${onScale(v)}`
			}))
		};
	});

	// ---- your word on the bird ---------------------------------------------------------------------

	const fail = (e: unknown, text: string) => ({ ok: false, text: e instanceof ApiError ? e.message : text });

	/** Set (or with null take back) the owner's word on the whole bird, and say what it did. */
	async function word(verdict: Verdict | null, next: 'yes' | 'never', done: (moved: number, days: number) => string) {
		if (busy) return;
		busy = true;
		said = null;
		try {
			const r = verdict ? await api.setVerdict(id, verdict) : await api.clearVerdict(id);
			const c = r.changed;
			await onchanged();
			void station.refreshReviewCount();
			said = { ok: true, text: done(c.established + c.restored + c.doubted + c.withdrawn, r.days) };
		} catch (e) {
			said = fail(e, 'That didn’t save. Is the station online?');
		} finally {
			busy = false;
		}
		// The button that was pressed has given way to the one that takes it back: the keyboard goes there.
		await tick();
		if (box && !box.contains(document.activeElement)) box.querySelector<HTMLElement>(`[data-word="${next}"]`)?.focus({ preventScroll: true });
	}

	const counted = (moved: number, days: number) => (moved ? `${plural(moved, 'detection')} of it ${moved === 1 ? 'counts' : 'count'} now, on ${plural(days, 'day')}.` : '');

	// (Each of these is taken back by the button that takes its place: "Undo" under the bird's mark,
	// "Count this bird again" where "Never count this bird" was.)
	function yes() {
		void word('here', 'yes', (moved, days) => `Confirmed. ${counted(moved, days)}`.trim());
	}

	function undoYes() {
		void word(null, 'yes', (moved) => (moved ? `Undone. ${plural(moved, 'detection')} ${moved === 1 ? 'is' : 'are'} waiting for your approval again.` : 'Undone. It’s no longer confirmed.'));
	}

	function never() {
		before = s.verdict;
		void word('not_here', 'never', (moved) => (moved ? `Left out. ${plural(moved, 'detection')} no longer ${moved === 1 ? 'counts' : 'count'}.` : 'Left out. It isn’t counted.'));
	}

	function again() {
		void word(before === 'not_here' ? null : before, 'never', (moved, days) => (moved ? `It counts again: ${plural(moved, 'detection')}, on ${plural(days, 'day')}.` : 'It isn’t left out any more.'));
		before = null;
	}

	/** The Undo beside what was just said (deleting has one). */
	async function takeBack() {
		const undo = said?.undo;
		if (!undo || busy) return;
		busy = true;
		try {
			await undo();
		} catch (e) {
			said = fail(e, 'That couldn’t be restored from here. Try Recently deleted.');
		} finally {
			busy = false;
		}
	}

	// ---- alerts and score --------------------------------------------------------------------------

	const ALERTS: { value: AlertMode; label: string }[] = [
		{ value: 'unusual', label: 'Like other birds' },
		{ value: 'news', label: 'Only when it’s news' },
		{ value: 'first_of_day', label: 'First of each day' },
		{ value: 'every', label: 'Every visit' },
		{ value: 'first_ever', label: 'Only the first time ever' },
		{ value: 'never', label: 'Never' }
	];
	const SCORES = [0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95];

	async function save(change: Parameters<typeof api.setPrefs>[1], text: string | ((r: Awaited<ReturnType<typeof api.setPrefs>>) => string)) {
		busy = true;
		said = null;
		try {
			const r = await api.setPrefs(id, change);
			await onchanged();
			if (r.changed.under || r.changed.given_back) void station.refreshReviewCount();
			said = { ok: true, text: typeof text === 'string' ? text : text(r) };
		} catch (e) {
			await Promise.resolve(onchanged()).catch(() => {}); // (the list shows what the station has again)
			said = fail(e, 'That didn’t save. Is the station online?');
		} finally {
			busy = false;
		}
	}

	/** A score of its own holds for what is heard from now on; for what was heard before when asked. */
	function count(score: number | null) {
		void save({ min_conf: score }, (r) => {
			const back = r.changed.given_back ?? 0;
			if (score === null) return back ? `Now using the station’s score. ${plural(back, 'detection')} ${back === 1 ? 'counts' : 'count'} again.` : 'Now using the station’s score.';
			const from = `This bird now needs a score of ${fixed(score, 2)} to count`;
			if (r.score_past) return `${from}, including its earlier detections. Lower scores won’t be recorded.`;
			return `${from}. Lower scores won’t be recorded.${d.own_score?.under ? '' : ' Earlier detections aren’t affected.'}`;
		});
	}

	function countEarlier(on: boolean) {
		void save({ score_past: !on }, (r) => {
			const n = (on ? r.changed.given_back : r.changed.under) ?? 0;
			return on ? `${plural(n, 'detection')} ${n === 1 ? 'counts' : 'count'} again.` : `${plural(n, 'detection')} ${n === 1 ? 'doesn’t' : 'don’t'} count any more. Nothing was deleted.`;
		});
	}

	// ---- deleting ----------------------------------------------------------------------------------

	const unpinned = $derived(s.recordings - s.recordings_pinned);
	let deleteOpen = $state(false);
	let what = $state<'recordings' | 'everything'>('recordings');

	function askDelete() {
		what = unpinned > 0 ? 'recordings' : 'everything';
		deleteOpen = true;
	}

	async function remove() {
		const chosen = what;
		busy = true;
		said = null;
		try {
			const done = await api.deleteBird(id, chosen);
			deleteOpen = false;
			await onchanged();
			const bird = id;
			said = {
				ok: true,
				text:
					chosen === 'recordings'
						? `${plural(done.deleted, 'recording')} deleted. The detections are still here. You can restore the recordings from Recently deleted for ${done.days} days.`
						: `${plural(done.deleted, 'detection')} deleted. You can restore them from Recently deleted for ${done.days} days.`,
				undo: async () => {
					if (chosen === 'recordings') await api.restoreRecordings({ deleted_utc_ms: done.deleted_utc_ms, species_id: bird });
					else await api.restoreDeleted({ deleted_utc_ms: done.deleted_utc_ms });
					await onchanged();
					said = { ok: true, text: 'Restored.' };
				}
			};
		} catch (e) {
			deleteOpen = false;
			said = fail(e, 'That didn’t work. Try again.');
		} finally {
			busy = false;
		}
	}
</script>

<section class="card box" id="rules" aria-labelledby="station-title" bind:this={box}>
	<h2 class="section-title" id="station-title">At your station</h2>

	<div class="stands">
		<p class="standing"><strong>{standing.word}.</strong> {standing.text}</p>
		{#if s.standing !== 'never' && s.detections}
			<p class="mark" class:yes={s.confirmed}>
				{#if s.confirmed}<Icon name="check" size={14} weight={2.4} />Confirmed by you{:else if s.standing === 'counts'}Identified by BirdNET{:else}Not confirmed yet{/if}
			</p>
		{/if}
		{#if rule}
			<p class="rule">
				{rule}
				{#if admin}<a href="/station/settings/detection#which-birds">Change it in Settings</a>{/if}
			</p>
		{/if}
		{#if alike}
			<p class="alike">
				<span class="alike-icon"><Icon name="alert" size={15} /></span>
				<span>
					<strong>It sounds like {aBird(alike.common_name)}.</strong>
					{alike.often}, BirdNET detects both at the same moment, so it may be hearing one bird and naming two.
					<a href="/birds/{alike.species_id}">Open the {alike.common_name}</a> to compare their recordings.
				</span>
			</p>
		{/if}
	</div>

	{#if member && s.standing !== 'never'}
		{#if s.verdict === 'here'}
			<button class="btn btn-quiet sm act" type="button" data-word="yes" disabled={busy} onclick={undoYes} aria-label="Undo your approval of the {name}">
				<Icon name="undo" size={15} />Undo
			</button>
		{:else if !s.confirmed}
			<!-- (Of a bird never heard here it is a quieter thing to say: nothing counts by it yet.) -->
			<button class="btn {s.detections ? 'btn-ink' : 'btn-line'} act" type="button" data-word="yes" disabled={busy} onclick={yes}><Icon name="check" size={17} weight={2.2} />Yes, I have this bird</button>
		{/if}
	{/if}

	{#if said}
		<p class={said.ok ? 'saved' : 'form-error'} role="status">
			<span>{said.text}</span>
			{#if said.undo}<button class="btn btn-line sm" type="button" disabled={busy} onclick={takeBack}><Icon name="undo" size={14} />Undo</button>{/if}
		</p>
	{/if}

	{#if likely}
		<div class="likely">
			<p class="likely-top"><strong>{likely.word}</strong><span><b class="mono">{likely.now}</b> on a scale of 0 to 100</span></p>
			<div class="likely-chart">
				<!-- (Each half-month has the whole height of the chart to be pointed at.) -->
				<div class="likely-year" role="img" aria-label="How often people near you report the {name} through the year. {likely.word}: {onScale(likely.now)}." use:tips>
					{#each likely.bars as b, i (i)}<span class="slot" data-tip={b.said}><i class={b.band} class:now={b.now} style:height="{Math.max(3, b.v)}%"></i></span>{/each}
					{#if likely.line !== null}<span class="line" style:bottom="{likely.line}%"></span>{/if}
				</div>
				<div class="axis" aria-hidden="true"><span>Jan</span><span>Apr</span><span>Jul</span><span>Oct</span><span>Dec</span></div>
			</div>
			<p class="caption">How often people near you report it through the year. {likely.lines}</p>
		</div>
	{/if}

	{#if member || d.prefs.min_conf != null}
		<div class="rows">
			{#if member}
				<label class="row">
					<span>Alerts</span>
					<select value={d.prefs.alerts} disabled={busy} onchange={(e) => {
						const mode = e.currentTarget.value as AlertMode;
						void save({ alerts: mode }, mode === 'never' ? `No alerts about the ${name}.` : 'Saved.');
					}}>
						{#each ALERTS as a (a.value)}<option value={a.value}>{a.label}</option>{/each}
					</select>
				</label>
			{/if}
			{#if admin}
				<label class="row">
					<span>Counts from a score of</span>
					<select
						value={d.prefs.min_conf ?? ''}
						disabled={busy}
						onchange={(e) => count(e.currentTarget.value === '' ? null : Number(e.currentTarget.value))}
					>
						<option value="">{fixed(d.station.min_conf, 2)}, the station’s</option>
						{#if d.prefs.min_conf != null && !SCORES.includes(d.prefs.min_conf)}<option value={d.prefs.min_conf}>{fixed(d.prefs.min_conf, 2)}</option>{/if}
						{#each SCORES as score (score)}<option value={score}>{fixed(score, 2)}</option>{/each}
					</select>
				</label>
			{:else if d.prefs.min_conf != null}
				<p class="row"><span>Counts from a score of</span><strong class="mono">{fixed(d.prefs.min_conf, 2)}</strong></p>
			{/if}
			{#if admin && d.own_score && (d.prefs.score_past ? d.own_score.held : d.own_score.under)}
				{@const n = d.prefs.score_past ? d.own_score.held : d.own_score.under}
				<div class="earlier">
					<p>
						{#if d.prefs.score_past}{plural(n, 'earlier detection')} below {fixed(d.own_score.score, 2)} {n === 1 ? 'isn’t' : 'aren’t'} counted.{:else}{plural(n, 'earlier detection')} scored below {fixed(d.own_score.score, 2)} and still {n === 1 ? 'counts' : 'count'}.{/if}
						{#if d.own_score.imported}Detections from {old} aren’t affected.{/if}
					</p>
					<button class="link" type="button" disabled={busy} onclick={() => countEarlier(!!d.prefs.score_past)}>{d.prefs.score_past ? (n === 1 ? 'Count it again' : 'Count them again') : n === 1 ? 'Don’t count it' : 'Don’t count them'}</button>
				</div>
			{/if}
		</div>
	{/if}

	{#if member || (admin && (s.detections || s.recordings))}
		<div class="quiet" id="data">
			{#if member}
				{#if s.standing === 'never'}
					<button class="link" type="button" data-word="never" disabled={busy} onclick={again}>Count this bird again</button>
				{:else}
					<button class="link" type="button" data-word="never" disabled={busy} onclick={never}>Never count this bird</button>
				{/if}
			{/if}
			{#if admin && (s.detections || s.recordings)}
				<button class="link" type="button" disabled={busy} onclick={askDelete}>{unpinned > 0 ? 'Delete its recordings…' : 'Delete its detections…'}</button>
			{/if}
		</div>
	{/if}
</section>

<ConfirmDialog
	bind:open={deleteOpen}
	title={what === 'everything' ? `Delete all detections of the ${name}?` : `Delete the ${name}’s recordings?`}
	action={what === 'everything' ? 'Delete everything' : 'Delete recordings'}
	danger
	{busy}
	onconfirm={remove}
>
	<div class="choice" role="radiogroup" aria-label="What to delete">
		{#if unpinned > 0}
			<label class:on={what === 'recordings'}>
				<input type="radio" name="delete-bird" value="recordings" bind:group={what} />
				<span>
					<strong>Only its recordings</strong>
					<span>
						Deletes
						{plural(unpinned, 'recording')}{!s.recordings_pinned && s.recording_bytes ? ` (${bytes(s.recording_bytes)})` : ''}{s.recordings_pinned ? ` and keeps its ${plural(s.recordings_pinned, 'pinned recording')}` : ''}.
						Its detections and counts stay the same, but there will be nothing to play for them.
					</span>
				</span>
			</label>
		{/if}
		{#if s.detections}
			<label class:on={what === 'everything'}>
				<input type="radio" name="delete-bird" value="everything" bind:group={what} />
				<span>
					<strong>Its detections and recordings</strong>
					<span>
						Deletes {plural(s.detections, 'detection')}, {s.recordings ? plural(s.recordings, 'recording') : 'no recordings'} and your
						answers about them, and removes the bird from your counts. Your notes, its photo and its settings stay.
					</span>
				</span>
			</label>
		{/if}
	</div>
	<p>You can restore them from Recently deleted for 30 days.</p>
</ConfirmDialog>

<style>
	.box {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 24px 26px;
		min-width: 0;
		scroll-margin-top: 16px;
	}
	.stands {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.standing {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.standing strong {
		font-weight: 650;
		color: var(--ink);
	}
	/* Whose word the bird rests on, as its card on the Birds page says it. */
	.mark {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 13.5px;
		font-weight: 500;
		line-height: 20px;
		color: var(--ink-3);
	}
	.mark::before {
		content: '';
		flex: none;
		width: 11px;
		height: 11px;
		border: 1.5px dashed var(--ink-3);
		border-radius: 50%;
	}
	.mark.yes {
		font-weight: 600;
		color: var(--moss-ink);
	}
	.mark.yes::before {
		content: none;
	}
	.rule,
	.alike {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.rule a,
	.alike a {
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.alike {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		padding: 10px 12px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ink);
	}
	.alike strong {
		font-weight: 600;
	}
	.alike-icon {
		display: inline-flex;
		flex: none;
		margin-top: 3px;
		color: var(--ember);
	}
	.act {
		align-self: flex-start;
	}
	.saved {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 8px 14px;
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
		line-height: 1.45;
	}

	/* How likely it is here: this week in words, and the year as bars. */
	.likely {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding-top: 14px;
		border-top: 1px solid var(--line);
	}
	.likely-top {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		justify-content: space-between;
		gap: 2px 10px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.likely-top strong {
		font-size: 15px;
		font-weight: 650;
		color: var(--ink);
	}
	.likely-top b {
		font-size: 19px;
		font-weight: 650;
		color: var(--ink);
	}
	.likely-chart {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.likely-year {
		position: relative;
		display: flex;
		align-items: stretch;
		height: 58px;
	}
	.slot {
		display: flex;
		flex: 1 1 0;
		align-items: flex-end;
		padding: 0 1px;
	}
	.slot i {
		flex: 1 1 auto;
		min-height: 2px;
		border-radius: 2px 2px 0 0;
		background: var(--line-2);
	}
	.slot i.likely {
		background: var(--moss);
	}
	.slot i.possible {
		background: var(--heat-2);
	}
	.slot i.now {
		outline: 2px solid var(--gold);
		outline-offset: 1px;
	}
	.slot:hover i {
		background: var(--ink-3);
	}
	.slot:hover i.likely {
		background: var(--ink);
	}
	/* From this line up, a new bird counts by itself. */
	.line {
		position: absolute;
		left: 0;
		right: 0;
		border-top: 1px dashed var(--ink-3);
		opacity: 0.55;
		pointer-events: none;
	}
	.axis {
		display: flex;
		justify-content: space-between;
		font-size: 11.5px;
		color: var(--ink-3);
	}
	.caption {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}

	/* Its alerts and its score: a line each. */
	.rows {
		display: flex;
		flex-direction: column;
		border-top: 1px solid var(--line);
	}
	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		min-height: 56px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.row + .row {
		border-top: 1px solid var(--line);
	}
	.row select {
		flex: 0 1 auto;
		min-width: 0;
		max-width: 62%;
		height: 40px;
		padding: 0 10px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font-size: 14px;
		font-weight: 600;
	}
	.row strong {
		font-weight: 650;
		color: var(--ink);
	}

	/* What was heard before a score was set, under the score itself. */
	.earlier {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 2px 14px;
		padding-bottom: 12px;
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.earlier p {
		flex: 1 1 190px;
		margin: 0;
	}

	/* What can't be read off at a glance sits last, as plain words. */
	.quiet {
		display: flex;
		flex-wrap: wrap;
		gap: 6px 18px;
		padding-top: 12px;
		border-top: 1px solid var(--line);
		scroll-margin-top: 16px;
	}
	.link {
		padding: 4px 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.link:hover:not(:disabled) {
		color: var(--ink);
	}
	.link:disabled {
		opacity: 0.55;
	}

	/* What to delete: two choices, each with what it takes away. */
	.choice {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.choice label {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 12px 14px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		cursor: pointer;
	}
	.choice label.on {
		border-color: var(--moss);
		background: var(--moss-soft);
	}
	.choice input {
		margin-top: 3px;
		accent-color: var(--moss);
	}
	.choice label > span {
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.choice strong {
		font-weight: 600;
		color: var(--ink);
	}

	@media (max-width: 760px) {
		.box {
			padding: 18px;
		}
		.act {
			height: 44px;
		}
		.row select {
			height: 44px;
		}
		.link {
			min-height: 44px;
		}
	}
</style>
