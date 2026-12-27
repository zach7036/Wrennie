<script lang="ts">
	/**
	 * Review → To check. One question at a time, about a bird: its clearest recording, and three
	 * answers (yes, I hear it; not in this one; can't tell). Each answer says in a line what it did,
	 * with Undo. Under the questions: the birds that wait for a yes with nothing left to play, which
	 * their owner can add or leave out by what they know; and spot checks, when the station picks any.
	 */
	import { onMount, tick } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import CompareClip from '$components/CompareClip.svelte';
	import Icon from '$components/Icon.svelte';
	import ReviewAnswer, { whatItDid, type Answered } from '$components/ReviewAnswer.svelte';
	import ReviewTop from '$components/ReviewTop.svelte';
	import ShowMore, { capped } from '$components/ShowMore.svelte';
	import Spectrogram from '$components/Spectrogram.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, type ReviewItem, type ReviewQueue, type SpotChecks, type WaitingBird } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { dayWord, number, plural, shortDate, time } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { oldApp } from '$lib/oldapp';
	import { onDay, outOf100, reported } from '$lib/review';
	import { station } from '$lib/station.svelte';
	import { aBird, STILL_YES } from '$lib/text';

	/** How many of the birds with nothing to play show before "Show all". */
	const OTHERS = 4;

	// What the page shows (the birds asked about, or the spot checks) and whether the list of birds
	// with nothing to play is opened: both in the address, so Back returns to the page as it was.
	const view = choices({ show: 'birds' as 'birds' | 'spot', all: false }, { show: ['birds', 'spot'] });

	let queue = $state<ReviewQueue | null>(null);
	let spot = $state<SpotChecks | null>(null);
	let error = $state<string | null>(null);
	let busy = $state(false);
	/** What the last answer did, in words, and the way to take it back. */
	let last = $state<{ lead: string; rest: string; undo: () => Promise<unknown> } | null>(null);
	let loop = $state(false);
	let slow = $state(false);
	/** The recording being asked about: its picture, and the button under it that plays it. */
	let tape = $state<Spectrogram | null>(null);
	/** The question's card, to bring whole into view when the next one is taller. */
	let card = $state<HTMLElement | null>(null);
	let playing = $state(false);
	let progress = $state(0);
	let duration = $state(0);
	// A whole question (the bird, its recording, the answers) shows at once in an ordinary laptop's
	// window: the photo and the recording's picture are drawn smaller in a lower window.
	let innerHeight = $state(900);
	let innerWidth = $state(1440);
	const phone = $derived(innerWidth <= 760);
	const roomy = $derived(!phone && innerHeight >= 860);

	const tz = $derived(station.tz);
	const today = $derived(station.info?.local_date);
	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	const spotting = $derived(view.value.show === 'spot');
	const items = $derived(spotting ? (spot?.items ?? []) : (queue?.items ?? []));
	const current = $derived<ReviewItem | null>(items[0] ?? null);
	const others = $derived(queue?.others ?? []);
	const loaded = $derived(queue !== null);

	async function load() {
		try {
			const [q, s] = await Promise.all([api.reviewQueue(5), api.spotChecks()]);
			queue = q;
			spot = s;
			station.sawQueue(q);
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	/**
	 * A question is not always as tall as the last (one has a recording to compare), and the line
	 * that says what an answer did moves it down: if it would show cut off, and the window has room
	 * for all of it, bring it whole into view.
	 */
	async function showWhole() {
		await tick();
		if (!card) return;
		const box = card.getBoundingClientRect();
		const style = getComputedStyle(card);
		const above = parseFloat(style.scrollMarginTop) || 0;
		const below = parseFloat(style.scrollMarginBottom) || 0;
		if (box.height > window.innerHeight - above - below) return; // too tall to show whole: the page stays where it is
		if (box.top < above) card.scrollIntoView({ block: 'start' });
		else if (box.bottom > window.innerHeight - below) card.scrollIntoView({ block: 'end' });
	}

	/** Something was said: say what it did, and ask the station what there is to ask now. */
	async function said(what: { lead: string; rest: string; undo: () => Promise<unknown> }) {
		last = what;
		await load();
		await showWhole();
	}

	const answered = (a: Answered) => said({ ...whatItDid(a), undo: () => api.undoReview(a.review_id) });

	async function act(work: () => Promise<void>) {
		if (busy) return;
		busy = true;
		error = null;
		try {
			await work();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const undo = () =>
		act(async () => {
			if (!last) return;
			await last.undo();
			void nowPlaying.check();
			last = null;
			await load();
			await showWhole();
		});

	/** "I have this bird", of one with nothing to play: it is on the list, with every day it was heard. */
	const have = (b: WaitingBird) =>
		act(async () => {
			const r = await api.setVerdict(b.species_id, 'here');
			await said({
				lead: `${b.common_name} is on your list.`,
				rest: r.days > 1 ? `All ${plural(r.days, 'day')} it was heard now count.` : r.days === 1 ? 'The day it was heard now counts.' : '',
				undo: () => api.clearVerdict(b.species_id)
			});
		});

	/** "Leave it out": it isn't counted, as before, and Review doesn't list it again. */
	const leave = (b: WaitingBird) =>
		act(async () => {
			await api.leaveOut(b.species_id);
			await said({ lead: `${b.common_name} stays out of your counts.`, rest: 'You can still add it from its own page.', undo: () => api.listAgain(b.species_id) });
		});

	onMount(() => {
		load();
		// Answers have their own keys (see ReviewAnswer); these are for listening, and for undo.
		const onKey = (e: KeyboardEvent) => {
			if (e.metaKey || e.ctrlKey || e.altKey) return;
			if (e.target instanceof HTMLElement && e.target.closest('input:not([type="checkbox"]), textarea, select, dialog')) return;
			if (e.repeat) return;
			const key = e.key.toLowerCase();
			if (key === 'l') loop = !loop;
			else if (key === 's') slow = !slow;
			else if ((key === 'z' || key === 'backspace') && last) {
				e.preventDefault();
				undo();
			}
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});

	const day = (iso: string) => onDay(dayWord(iso, today));
	/** How often people near the station report the bird in the week it was heard, as a clause. */
	const near = (item: ReviewItem, when: string) =>
		item.likely_then == null ? '' : `, ${when} when people near you ${reported(item.likely_then)}${outOf100(item.likely_then)}`;

	/** The mark above the question: where the bird stands. */
	const standing = $derived.by(() => {
		if (!current) return { label: '', tone: 'chip-quiet' };
		if (current.kind === 'spot') return { label: 'Spot check', tone: 'chip-quiet' };
		if (current.kind === 'new') return { label: 'Counts already', tone: 'chip-moss' };
		return { label: current.kind === 'again' ? 'Not counted' : 'Waits for your approval', tone: 'chip-ember' };
	});

	/** Why the question is asked, and what the bird's standing is, in a sentence or two under it. */
	const why = $derived.by(() => {
		if (!current) return '';
		const days = current.heard_days ?? 1;
		if (current.kind === 'spot') return `Heard ${day(current.local_date)} at ${time(current.start_utc_ms, tz)}. It already counts. Your answer just helps show how often Wrennie is right.`;
		if (current.kind === 'again') {
			return `You said no to its earlier recordings, so this bird isn’t counted. A clearly better recording came in ${day(current.local_date)}. If you say yes, the bird goes on your list.`;
		}
		if (current.kind === 'new') {
			const heard = days > 1 && current.first_date ? `Heard on ${plural(days, 'day')} since ${shortDate(current.first_date)}` : `First heard ${day(current.first_date ?? current.local_date)}`;
			const likely = current.likely_then != null && current.likely_then >= 50;
			return `${heard}${likely ? near(current, 'at a time of year') : ''}. It’s already on your list. Listen to confirm it.`;
		}
		const lastDay = current.last_date ?? current.local_date;
		const heard = days > 1 ? `Heard on ${plural(days, 'day')}, the last ${day(lastDay)}` : `Heard ${day(lastDay)}`;
		return `${heard}${near(current, 'at a time of year')}. It isn’t counted until you say yes.`;
	});

	/** The line under the recording's picture: when it was heard, how sure BirdNET was, and which recording of the bird's it is. */
	const caption = $derived.by(() => {
		if (!current) return '';
		const parts = [`${dayWord(current.local_date, today)} at ${time(current.start_utc_ms, tz)}`, `BirdNET: ${current.confidence_word.toLowerCase()}`];
		if (current.recording && current.recording.of > 1) parts.push(`recording ${current.recording.n} of ${current.recording.of}`);
		return parts.join(' · ');
	});

	const alike = $derived(current?.like ?? null);
	const clock = (s: number) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;

	/** The birds asked about after this one, by name. */
	const next = $derived.by(() => {
		if (spotting || !queue || queue.items.length < 2) return '';
		const names = queue.items.slice(1).map((i) => i.common_name);
		const more = queue.total - queue.items.length;
		return `Next: ${names.join(', ')}${more > 0 ? `, and ${number(more)} more` : ''}`;
	});

	const imported = $derived(others.length > 0 && others.every((b) => b.imported));
	const othersTitle = $derived(
		imported ? `${plural(others.length, 'less usual bird')} from ${old}` : others.length === 1 ? 'One less usual bird with nothing to play' : `${number(others.length)} less usual birds with nothing to play`
	);
</script>

<svelte:head><title>Review · Wrennie</title></svelte:head>
<svelte:window bind:innerHeight bind:innerWidth />

{#snippet lede()}This is optional. Wrennie works fine without your answers.{/snippet}

<ReviewTop {lede} />

{#if error && !loaded}
	<p class="card note" role="alert">Couldn’t load Review: {error}</p>
{:else if !loaded}
	<div class="skeleton wait" aria-hidden="true"></div>
{:else}
	{#if last}
		<div class="done" role="status">
			<span class="done-mark"><Icon name="check" size={18} weight={2.25} /></span>
			<span class="done-text"><strong>{last.lead}</strong>{#if last.rest}{' '}{last.rest}{/if}</span>
			<button class="btn btn-line sm" type="button" onclick={undo} disabled={busy} title="Take that back (Z)"><Icon name="undo" size={15} />Undo</button>
		</div>
	{/if}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}

	{#if current}
		<section class="card ask" class:roomy aria-labelledby="question" bind:this={card}>
			<div class="q">
				<div class="q-art"><BirdArt sci={current.sci_name} size={phone ? 84 : roomy ? 132 : 100} radius={phone ? 16 : 18} /></div>
				<div class="q-head">
					<p class="meta"><span class="chip {standing.tone}">{standing.label}</span></p>
					<h2 id="question">Do you hear {aBird(current.common_name)}?</h2>
					<p class="still">{STILL_YES}</p>
					<p class="why">{why} <a class="latin" href="/birds/{current.species_id}">{current.sci_name}</a></p>
				</div>
			</div>

			<div class="tape">
				{#key `${current.id}:${roomy}`}
					<Spectrogram
						bind:this={tape}
						bind:playing
						bind:progress
						bind:duration
						src={current.clip?.url ?? null}
						height={phone ? 120 : roomy ? 150 : 100}
						axis
						plain
						rate={slow ? 0.5 : 1}
						{loop}
						menu
						info={current.clip}
						detection={current.id}
						label="recording to check"
					/>
				{/key}
				<div class="ctl">
					<button class="btn btn-gold play" type="button" onclick={() => tape?.toggle()} disabled={!current.clip} aria-label={playing ? 'Pause this recording' : 'Play this recording'}>
						<Icon name={playing ? 'pause' : 'play'} size={17} />
					</button>
					<span class="cap">
						<span>{caption}</span>
						{#if duration}<span class="time mono">{clock(progress * duration)} / {clock(duration)}</span>{/if}
					</span>
					<div class="tools" role="group" aria-label="Listening tools">
						<button class="tool" type="button" class:on={loop} aria-pressed={loop} onclick={() => (loop = !loop)}><Icon name="loop" size={14} />Loop<kbd>L</kbd></button>
						<button class="tool" type="button" class:on={slow} aria-pressed={slow} onclick={() => (slow = !slow)}>Half speed<kbd>S</kbd></button>
					</div>
				</div>
			</div>

			{#if alike}
				<p class="mix">
					<Icon name="alert" size={17} />
					<span>
						<strong>This may be a mix-up.</strong>
						{alike.times >= 10 ? 'Nearly every time' : `${alike.times} times in 10`}, BirdNET names {aBird(alike.common_name)} at the same moment.
						{#if alike.recording?.clip}Compare the two.{/if}
					</span>
				</p>
				{#if alike.recording?.clip}
					<div class="compare">
						<CompareClip
							sci={alike.sci_name}
							title={alike.common_name}
							note="Sounds like it · heard {day(alike.recording.local_date)}"
							src={alike.recording.clip.url}
							label="{aBird(alike.common_name)} heard here, to compare"
							rate={slow ? 0.5 : 1}
							{loop}
							height={30}
						/>
					</div>
				{/if}
			{/if}

			{#key current.id}
				<ReviewAnswer item={current} question={current.kind !== 'spot'} keys {alike} bind:busy onanswered={answered} />
			{/key}
		</section>
		{#if next}<p class="next">{next}</p>{/if}
		{#if spotting}
			<p class="next">
				{plural(spot?.waiting ?? 0, 'spot check')} waiting.
				<button class="link" type="button" onclick={() => view.set({ show: 'birds' })}>Back to the birds to check</button>
			</p>
		{/if}
	{:else}
		<section class="card empty">
			<span class="done-icon"><Icon name="check" size={28} weight={2} /></span>
			{#if spotting}
				<h2>No spot checks waiting</h2>
				<p>Wrennie picks a few of each day’s detections every night.</p>
				<button class="btn btn-line" type="button" onclick={() => view.set({ show: 'birds' })}>Back to the birds to check</button>
			{:else}
				<h2>All checked</h2>
				<p>You’re all caught up. Wrennie will ask when it hears a bird that’s new here or less usual for the time of year.</p>
			{/if}
		</section>
	{/if}

	{#if others.length && !spotting}
		<section class="card panel" aria-labelledby="others-title">
			<div class="panel-top">
				<h2 class="section-title" id="others-title">{othersTitle}</h2>
				<p>
					{imported ? `${old} heard these` : others.length === 1 ? 'This one was heard' : 'These were heard'} when {others.length === 1 ? 'it was' : 'they were'} less
					usual here, and there’s no recording to play. If you know you have {others.length === 1 ? 'it' : 'one'}, say so and it will count.
				</p>
			</div>
			<ul class="rows">
				{#each capped(others, OTHERS, view.value.all) as b (b.species_id)}
					<li class="row">
						<BirdArt sci={b.sci_name} size={44} radius={12} />
						<span class="row-text">
							<a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a>
							<small>
								Heard on {plural(b.days, 'day')}, last {onDay(shortDate(b.last_date))}{#if b.said_no}. You said no to {plural(b.said_no, 'recording')} of it{/if}
							</small>
						</span>
						<span class="row-acts">
							<button class="btn btn-line sm" type="button" onclick={() => have(b)} disabled={busy} aria-label="I have this bird: {b.common_name}">I have this bird</button>
							<button class="btn btn-quiet sm" type="button" onclick={() => leave(b)} disabled={busy} aria-label="Leave it out: {b.common_name}">Leave it out</button>
						</span>
					</li>
				{/each}
			</ul>
			<ShowMore total={others.length} limit={OTHERS} what="birds" bind:open={() => view.value.all, (v) => view.set({ all: v })} />
		</section>
	{/if}

	{#if spot && !spotting && (spot.waiting > 0 || (spot.per_day > 0 && auth.can('admin')))}
		<section class="card panel spots" aria-labelledby="spot-title">
			<div class="panel-top">
				<h2 class="section-title" id="spot-title">Spot checks</h2>
				<p>
					{#if spot.waiting}
						{spot.waiting === 1 ? 'One detection that already counts' : `${number(spot.waiting)} detections that already count`}, picked at random. Your answers show how often Wrennie is right.
					{:else}
						None waiting. Wrennie picks {spot.per_day === 1 ? 'one' : number(spot.per_day)} of each day’s detections every night.
					{/if}
				</p>
			</div>
			{#if spot.waiting}
				<button class="btn btn-line sm" type="button" onclick={() => view.set({ show: 'spot' })}>{spot.waiting === 1 ? 'Listen to it' : 'Listen to a few'}</button>
			{/if}
		</section>
	{/if}
{/if}

<style>
	.note {
		padding: 22px;
		color: var(--ink-2);
	}
	.wait {
		height: 440px;
		border-radius: var(--radius-lg);
	}
	/* What the last answer did, with the way back. */
	.done {
		display: flex;
		align-items: center;
		gap: 12px;
		max-width: 860px;
		margin-bottom: 14px;
		padding: 10px 14px;
		border-radius: 14px;
		background: var(--moss-soft);
		color: var(--ink);
		font-size: 14.5px;
		line-height: 1.4;
	}
	.done-mark {
		display: grid;
		place-items: center;
		flex: none;
		color: var(--moss-ink);
	}
	.done-text {
		flex: 1;
		min-width: 0;
	}
	.done-text strong {
		font-weight: 650;
	}
	.done .btn {
		flex: none;
		background: var(--surface);
	}
	/* A question shows whole in an ordinary laptop's window: nothing of it is cut off below. */
	.ask {
		display: flex;
		flex-direction: column;
		gap: 12px;
		max-width: 860px;
		min-width: 0;
		padding: 20px 24px;
		scroll-margin: 12px 0;
	}
	.q {
		display: flex;
		align-items: center;
		gap: 22px;
	}
	.q-art {
		flex: none;
	}
	.q-head {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 6px;
		min-width: 0;
	}
	.q h2 {
		font-family: var(--serif);
		font-optical-sizing: auto;
		font-weight: 500;
		font-size: clamp(26px, 2.4vw, 34px);
		line-height: 1.08;
		letter-spacing: -0.018em;
	}
	.still {
		font-size: 15px;
		line-height: 1.4;
	}
	.why {
		max-width: 62ch;
		font-size: 14.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.why .latin {
		white-space: nowrap;
		color: var(--ink-3);
	}
	/* The recording stands on a dark ground, light or dark theme alike: what stands on it, the
	   recording's picture included, is drawn for a dark ground. */
	.tape {
		color-scheme: dark;
		--paper: var(--deep);
		--surface: var(--deep-2);
		--sunken: var(--deep);
		--line: var(--deep-line);
		--line-2: var(--deep-line);
		--ink: var(--on-deep);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
		--moss: var(--on-deep);
		--moss-ink: var(--on-deep);
		--moss-soft: var(--deep-line);
		--ember: var(--gold);
		--spec-bg: var(--deep-2);
		--spec-ink: var(--gold);
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
		padding: 12px;
		border-radius: 18px;
		background: var(--deep);
		color: var(--on-deep);
	}
	.ctl {
		display: flex;
		align-items: center;
		gap: 12px;
		min-height: 36px;
	}
	.play {
		width: 44px;
		padding: 0;
		flex: none;
	}
	.cap {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		gap: 2px 12px;
		min-width: 0;
		font-size: 13px;
		line-height: 1.35;
		color: var(--on-deep);
	}
	.time {
		font-weight: 500;
		color: var(--on-deep-2);
		white-space: nowrap;
	}
	.tools {
		display: flex;
		flex: none;
		gap: 6px;
	}
	.tool {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		height: 30px;
		padding: 0 12px;
		border: 0;
		border-radius: 999px;
		background: var(--deep-2);
		color: var(--on-deep);
		font-size: 13px;
		font-weight: 600;
		white-space: nowrap;
	}
	.tool:hover {
		background: var(--deep-line);
	}
	.tool.on {
		background: var(--on-deep);
		color: var(--deep);
	}
	kbd {
		display: inline-grid;
		place-items: center;
		min-width: 18px;
		height: 18px;
		padding: 0 4px;
		border-radius: 5px;
		background: color-mix(in oklab, currentColor 16%, transparent);
		font-family: var(--sans);
		font-size: 10.5px;
		font-weight: 600;
		line-height: 1;
	}
	/* What is known of a bird that may be a mix-up. */
	.mix {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		padding: 7px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		font-size: 14px;
		line-height: 1.45;
	}
	.mix :global(svg) {
		flex: none;
		margin-top: 2px;
		color: var(--ember);
	}
	.mix strong {
		font-weight: 650;
	}
	.compare {
		display: flex;
		flex-direction: column;
	}
	.next {
		max-width: 860px;
		margin: 12px 4px 0;
		font-size: 14px;
		color: var(--ink-2);
	}
	.link {
		border: 0;
		background: none;
		padding: 0;
		color: var(--moss-ink);
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.empty {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 10px;
		max-width: 860px;
		padding: 44px 24px;
		text-align: center;
	}
	.empty h2 {
		font-family: var(--serif);
		font-optical-sizing: auto;
		font-weight: 400;
		font-size: 30px;
		letter-spacing: -0.015em;
	}
	.empty p {
		max-width: 46ch;
		color: var(--ink-2);
	}
	.done-icon {
		display: grid;
		place-items: center;
		width: 52px;
		height: 52px;
		border-radius: 999px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	/* The lists under the questions. */
	.panel {
		display: flex;
		flex-direction: column;
		gap: 12px;
		max-width: 860px;
		margin-top: 20px;
		padding: 20px 24px;
	}
	.panel-top p {
		max-width: 68ch;
		margin-top: 4px;
		font-size: 14.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.spots {
		flex-direction: row;
		align-items: center;
		justify-content: space-between;
		gap: 12px 20px;
		flex-wrap: wrap;
	}
	.spots .panel-top {
		flex: 1 1 320px;
	}
	.rows {
		display: flex;
		flex-direction: column;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.row {
		display: flex;
		align-items: center;
		gap: 12px 14px;
		padding: 10px 0;
		border-top: 1px solid var(--line);
	}
	.row:first-child {
		border-top: 0;
	}
	.row-text {
		display: flex;
		flex: 1 1 200px;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.row-text .bird-name {
		font-size: 17px;
	}
	.row-text small {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.row-acts {
		display: flex;
		flex: none;
		gap: 6px;
	}
	@media (max-width: 760px) {
		.ask,
		.panel {
			padding: 16px;
		}
		/* (On a phone the bars along its top and its foot cover the page's ends.) */
		.ask {
			scroll-margin: 76px 0 104px;
		}
		.q {
			gap: 14px;
		}
		.q h2 {
			font-size: 24px;
		}
		.why {
			font-size: 14px;
		}
		.ctl {
			flex-wrap: wrap;
		}
		/* What the recording is has a line of its own, above the buttons that play it. */
		.cap {
			order: -1;
			flex: 1 1 100%;
		}
		.tools {
			gap: 4px;
			margin-left: auto;
		}
		.tool {
			height: 36px;
		}
		kbd {
			display: none;
		}
		.done {
			align-items: flex-start;
		}
		.row {
			flex-wrap: wrap;
		}
		.row-acts {
			flex: 1 1 100%;
			padding-left: 58px;
		}
		.row-acts .btn {
			min-height: 40px;
		}
		.empty {
			padding: 32px 16px;
		}
	}
</style>
