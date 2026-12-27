<script lang="ts">
	/**
	 * Review → Your answers. What was said, bird by bird: how many of its recordings were confirmed,
	 * how many weren't it, and what that comes to. "Change" opens a bird to its recordings, where each
	 * answer can be changed (the recording is there to listen to again) or taken back.
	 */
	import { untrack } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import ReviewAnswer, { saidLabel, whatItDid, type Answered } from '$components/ReviewAnswer.svelte';
	import ReviewRow from '$components/ReviewRow.svelte';
	import ReviewTop from '$components/ReviewTop.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, type AnsweredBird, type AnsweredItem, type ReviewItem } from '$lib/api';
	import { dayWord, number, plural, shortDate, time } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { oldApp } from '$lib/oldapp';
	import { station } from '$lib/station.svelte';

	const PAGE = 50;
	type Show = 'all' | 'yes' | 'no' | 'unsure';

	// Which answers are listed, and which bird is opened: in the address, so Back returns to them.
	const view = choices({ show: 'all' as Show, bird: 0 }, { show: ['all', 'yes', 'no', 'unsure'] });

	let birds = $state<AnsweredBird[] | null>(null);
	/** The opened bird's answers, recording by recording. */
	let answers = $state<AnsweredItem[] | null>(null);
	let more = $state(false);
	let several = $state(false);
	/** The recording whose answer is being changed. */
	let changing = $state<number | null>(null);
	let error = $state<string | null>(null);
	let note = $state<string | null>(null);
	let busy = $state(false);
	let asked = 0;

	const tz = $derived(station.tz);
	const today = $derived(station.info?.local_date);
	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	/** Which of the three piles a bird's answers come to ("never" is a no to the whole bird). */
	const pile = (b: AnsweredBird): Exclude<Show, 'all'> => (b.said === 'yes' ? 'yes' : b.said === 'unsure' ? 'unsure' : 'no');
	const counts = $derived.by(() => {
		const n = { all: birds?.length ?? 0, yes: 0, no: 0, unsure: 0 };
		for (const b of birds ?? []) n[pile(b)]++;
		return n;
	});
	const pills = $derived(
		(
			[
				{ key: 'all', label: 'All' },
				{ key: 'yes', label: 'Confirmed' },
				{ key: 'no', label: 'Not it' },
				{ key: 'unsure', label: 'Can’t tell' }
			] as { key: Show; label: string }[]
		).filter((p) => p.key !== 'unsure' || counts.unsure > 0 || view.value.show === 'unsure')
	);
	const rows = $derived((birds ?? []).filter((b) => view.value.show === 'all' || pile(b) === view.value.show));

	async function loadBirds() {
		try {
			birds = (await api.answeredBirds()).items;
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function loadAnswers(species_id: number, keep = PAGE) {
		const mine = ++asked;
		try {
			const got = await api.answers({ species_id, limit: Math.min(100, Math.max(PAGE, keep)) });
			if (mine !== asked) return;
			answers = got.items;
			more = got.more;
			several = got.several_people;
		} catch (e) {
			if (mine === asked) error = e instanceof Error ? e.message : String(e);
		}
	}

	async function showMore() {
		const last = answers?.at(-1);
		if (!last || busy || !view.value.bird) return;
		busy = true;
		try {
			const got = await api.answers({ species_id: view.value.bird, before: last.answer.review_id, limit: PAGE });
			answers = [...(answers ?? []), ...got.items];
			more = got.more;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	$effect(() => {
		untrack(loadBirds);
	});
	// A bird is opened (or another is): read its answers.
	$effect(() => {
		const bird = view.value.bird;
		untrack(() => {
			answers = null;
			changing = null;
			if (bird) loadAnswers(bird);
			else asked++;
		});
	});

	/** Something changed: read everything again, quietly, and tell the rest of the app. */
	async function refresh() {
		station.refreshReviewCount();
		await Promise.all([loadBirds(), view.value.bird ? loadAnswers(view.value.bird, answers?.length ?? PAGE) : Promise.resolve()]);
	}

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

	const takeBack = (item: AnsweredItem) =>
		act(async () => {
			await api.takeBackAnswer(item.answer.review_id);
			void nowPlaying.check();
			const many = item.answer.detections > 1 ? ` (the whole visit, ${item.answer.detections} detections)` : '';
			note = `Your answer about the ${item.common_name} was taken back${many}. If the bird still needs an answer, Review will ask again.`;
			await refresh();
		});

	/** "I have this bird", said on its page, in Review or in Birds: taken back, its recordings decide again. */
	const takeBackWord = (b: AnsweredBird) =>
		act(async () => {
			await api.clearVerdict(b.species_id);
			note = `Your answer that you have the ${b.common_name} was taken back.`;
			await refresh();
		});

	function changed(a: Answered) {
		const did = whatItDid(a);
		note = `Changed. ${did.lead}${did.rest ? ` ${did.rest}` : ''}`;
		changing = null;
		void refresh();
	}

	/** An answered detection as the answer buttons take it. */
	const asItem = (item: AnsweredItem): ReviewItem => ({ ...item, kind: 'spot' });

	/** What a bird's answers come to, as the mark at the end of its row. */
	function mark(b: AnsweredBird): { label: string; icon: IconName | null; tone: 'yes' | 'no' | 'quiet' } {
		if (b.said === 'yes') return { label: 'Confirmed', icon: 'check', tone: 'yes' };
		if (b.said === 'never') return { label: 'Left out', icon: null, tone: 'quiet' };
		if (b.said === 'unsure') return { label: 'Can’t tell', icon: null, tone: 'quiet' };
		return { label: b.dropped ? 'Not it, set aside' : 'Not it', icon: null, tone: 'no' };
	}

	/** A bird's answers in a line: how many recordings were said to be what, and the latest of them. */
	function line(b: AnsweredBird): string {
		const parts: string[] = [];
		if (b.yes) parts.push(`${plural(b.yes, 'recording')} confirmed`);
		if (b.no) parts.push(b.yes ? `${number(b.no)} not it` : `${plural(b.no, 'recording')} not it`);
		if (b.unsure) parts.push(b.yes || b.no ? `${number(b.unsure)} you couldn’t tell` : `${plural(b.unsure, 'recording')} you couldn’t tell`);
		if (b.verdict === 'here') parts.push(parts.length ? 'and you said you have it' : 'You said you have this bird');
		if (b.verdict === 'not_here') parts.push(parts.length ? 'and you left the bird out' : 'You left this bird out');
		const said = parts.join(', ');
		return b.latest ? `${said}${said ? ', ' : ''}the latest from ${shortDate(b.latest)}` : said;
	}

	const label = (item: AnsweredItem) => saidLabel({ said: item.answer.said, named: item.common_name });
	/** When a recording was heard: what its row is called, under its bird. */
	const heardAt = (item: AnsweredItem) => `${dayWord(item.local_date, today)} at ${time(item.start_utc_ms, tz)}`;
	/** What else there is to say about an answered recording, in one line (often nothing). */
	const about = (item: AnsweredItem) =>
		[
			item.answer.heard_as && `BirdNET said ${item.answer.heard_as}`,
			item.answer.detections > 1 && `the whole visit (${item.answer.detections} detections)`,
			several && item.answer.answered_by && `by ${item.answer.answered_by}`,
			item.answer.from_birdnet_pi && `from ${old}`
		]
			.filter(Boolean)
			.join(' · ');
</script>

<svelte:head><title>Your answers · Review · Wrennie</title></svelte:head>

{#snippet lede()}Everything you’ve told Wrennie in Review. Your answers make it a little more or less strict with each bird.{/snippet}

<ReviewTop {lede} />

{#if birds && birds.length}
	<div class="pills" role="group" aria-label="Which answers">
		{#each pills as p (p.key)}
			<button type="button" class:on={view.value.show === p.key} aria-pressed={view.value.show === p.key} onclick={() => view.set({ show: p.key })}>
				{p.label}<span class="count">{number(counts[p.key])}</span>
			</button>
		{/each}
	</div>
{/if}

{#if note}<p class="said" role="status">{note}</p>{/if}
{#if error}<p class="form-error" role="alert">{error}</p>{/if}

{#if !birds}
	{#if !error}<div class="skeleton wait" aria-hidden="true"></div>{/if}
{:else if !rows.length}
	<section class="card none">
		<p>{birds.length ? 'No answers of that kind.' : 'No answers yet. Your answers in Review will show up here.'}</p>
	</section>
{:else}
	<ul class="card list">
		{#each rows as b (b.species_id)}
			{@const m = mark(b)}
			{@const opened = view.value.bird === b.species_id}
			<li class="bird" class:opened>
				<div class="bird-row">
					<BirdArt sci={b.sci_name} size={44} radius={12} />
					<span class="text">
						<a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a>
						<small>{line(b)}</small>
					</span>
					<span class="mark {m.tone}">{#if m.icon}<Icon name={m.icon} size={14} weight={2.4} />{/if}{m.label}</span>
					<button
						class="btn btn-quiet sm change"
						type="button"
						aria-expanded={opened}
						aria-label="{opened ? 'Close' : 'Change'} your answers about the {b.common_name}"
						onclick={() => view.set({ bird: opened ? 0 : b.species_id })}
					>
						{opened ? 'Close' : 'Change'}
					</button>
				</div>
				{#if opened}
					<div class="its">
						{#if b.verdict === 'here'}
							<p class="word">
								<span>You said you have this bird, so it counts whenever it’s heard clearly.</span>
								<button class="btn btn-line sm" type="button" onclick={() => takeBackWord(b)} disabled={busy}>Take that back</button>
							</p>
						{:else if b.verdict === 'not_here'}
							<p class="word">
								<span>You left this bird out, so it isn’t counted.</span>
								<a class="btn btn-line sm" href="/birds/{b.species_id}">Change that on its page</a>
							</p>
						{:else if b.dropped}
							<p class="word">
								<span>You said no to each recording Review played, so this bird isn’t counted for now. Take an answer back and Review will ask again.</span>
							</p>
						{/if}
						{#if !answers}
							<div class="skeleton wait small" aria-hidden="true"></div>
						{:else if answers.length}
							<ul class="answers" aria-label="Your answers about the {b.common_name}">
								{#each answers as item (item.answer.review_id)}
									{@const v = label(item)}
									{@const mine = changing === item.id}
									<ReviewRow {item} title={heardAt(item)} href="/detections/{item.id}" line={about(item)} heard="{dayWord(item.local_date, today)} · {time(item.start_utc_ms, tz)}" open={mine}>
										{#snippet told()}
											<span class="verdict {v.tone}"><Icon name={v.icon} size={15} weight={2.25} />{v.label}</span>
										{/snippet}
										{#snippet actions()}
											<button class="btn btn-line sm change" type="button" aria-expanded={mine} onclick={() => (changing = mine ? null : item.id)}>
												{mine ? 'Close' : 'Change'}
											</button>
											<button class="btn btn-quiet sm" type="button" onclick={() => takeBack(item)} disabled={busy} aria-label="Take back the answer about the {item.common_name}">
												Take back
											</button>
										{/snippet}
										{#snippet detail()}
											<ReviewAnswer item={asItem(item)} explain={false} bind:busy onanswered={changed} />
										{/snippet}
									</ReviewRow>
								{/each}
							</ul>
							{#if more}
								<div class="more-row"><button class="btn btn-line sm" type="button" onclick={showMore} disabled={busy}>Show more</button></div>
							{/if}
						{:else if !b.verdict}
							<p class="word"><span>There are no answers left about its recordings.</span></p>
						{/if}
					</div>
				{/if}
			</li>
		{/each}
	</ul>
{/if}

<style>
	.pills {
		margin-bottom: 16px;
	}
	.said {
		padding: 10px 16px;
		margin-bottom: 16px;
		border-radius: var(--radius);
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14.5px;
	}
	.wait {
		height: 360px;
		border-radius: var(--radius-lg);
	}
	.wait.small {
		height: 72px;
		margin: 8px 0 16px;
	}
	/* (Wide enough for a bird's recordings, each with its answer, to stand in one line.) */
	.list {
		list-style: none;
		max-width: 1040px;
		margin: 0;
		padding: 4px 20px;
	}
	.bird {
		border-top: 1px solid var(--line);
	}
	.bird:first-child {
		border-top: 0;
	}
	.bird-row {
		display: flex;
		align-items: center;
		gap: 14px;
		min-height: 68px;
		padding: 10px 0;
	}
	.text {
		display: flex;
		flex: 1;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.text .bird-name {
		width: fit-content;
		max-width: 100%;
		font-size: 17px;
		line-height: 1.25;
	}
	.text .bird-name:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.text small {
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.mark {
		display: inline-flex;
		align-items: center;
		flex: none;
		gap: 5px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-2);
	}
	.mark.yes {
		color: var(--moss-ink);
	}
	/* (As wide open or closed, so the rows' ends stay in line.) */
	.change {
		flex: none;
		min-width: 76px;
	}
	/* A bird opened: its recordings, each with its answer, set in from the bird's own row. */
	.its {
		padding: 0 0 12px 58px;
	}
	.word {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 14px;
		padding: 2px 0 12px;
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.word span {
		flex: 1 1 280px;
		max-width: 64ch;
	}
	.answers {
		list-style: none;
		margin: 0;
		padding: 0;
		border-top: 1px solid var(--line);
	}
	.verdict {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 13.5px;
		font-weight: 600;
		line-height: 1.3;
		color: var(--ink-2);
	}
	.verdict :global(svg) {
		flex: none;
	}
	.verdict.yes {
		color: var(--moss-ink);
	}
	.verdict.no {
		color: var(--ember);
	}
	.more-row {
		display: flex;
		justify-content: center;
		padding-top: 12px;
	}
	.none {
		padding: 22px;
		color: var(--ink-2);
	}
	@media (pointer: coarse) {
		.list :global(.btn.sm) {
			min-height: 44px;
		}
		.list :global(.play-button) {
			width: 44px;
			height: 44px;
		}
	}
	@media (max-width: 760px) {
		.list {
			padding: 2px 14px;
		}
		.bird-row {
			flex-wrap: wrap;
			gap: 8px 12px;
		}
		.text {
			flex: 1 1 60%;
		}
		/* What the answers come to goes under the bird, beside the way to change them. */
		.mark {
			flex: 1;
			padding-left: 56px;
		}
		.its {
			padding-left: 0;
		}
	}
</style>
