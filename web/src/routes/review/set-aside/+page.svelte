<script lang="ts">
	/**
	 * Review → Set aside. Birds heard in the last weeks at a time of year when they are unlikely
	 * here: not counted, not asked about. Whoever saw one can say "It was here". And, apart from
	 * those, the birds set aside because every recording Review played of them got a no: "Ask me
	 * again" takes the last of those answers back, so the bird is under To check again.
	 */
	import { onMount } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import ReviewTop from '$components/ReviewTop.svelte';
	import { api, requestId, type AsideBird, type DroppedBird, type SetAside } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { plural, shortDate } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { onDay, outOf100, reported } from '$lib/review';
	import { station } from '$lib/station.svelte';

	let data = $state<SetAside | null>(null);
	let error = $state<string | null>(null);
	let busy = $state(false);
	/** What was just done, in words, and the way to take it back (where there is one). */
	let last = $state<{ lead: string; rest: string; undo: (() => Promise<unknown>) | null } | null>(null);

	const days = $derived(data?.days ?? 30);
	const dropped = $derived(data?.dropped ?? []);

	async function load() {
		try {
			data = await api.setAside();
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	onMount(() => {
		load();
		const onKey = (e: KeyboardEvent) => {
			if (e.metaKey || e.ctrlKey || e.altKey || !last?.undo) return;
			if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, dialog')) return;
			if (e.key.toLowerCase() !== 'z') return;
			e.preventDefault();
			undo();
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});

	async function act(work: () => Promise<void>) {
		if (busy) return;
		busy = true;
		error = null;
		try {
			await work();
			station.refreshReviewCount();
			void nowPlaying.check();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const undo = () =>
		act(async () => {
			if (!last?.undo) return;
			await last.undo();
			last = null;
			await load();
		});

	/** "It was here": the bird counts on the days it was heard, and for a while after. */
	const wasHere = (b: AsideBird) =>
		act(async () => {
			const r = await api.itWasHere(b.species_id);
			last = { lead: `${b.common_name}: counted.`, rest: `It can count for the next ${plural(data?.season_days ?? 30, 'day')}.`, undo: () => api.undoReview(r.review_id) };
			await load();
		});

	/**
	 * "Ask me again", of a bird set aside after a no to each recording: the answer that set it aside
	 * is taken back, so Review asks about the bird again, with that recording. No other answer is
	 * touched.
	 */
	const again = (b: DroppedBird) =>
		act(async () => {
			if (b.review_id == null) throw new Error(`“Your answers” lists each answer about the ${b.common_name}: take one back there, and Review asks again.`);
			// What that answer said, so that Undo can give it again.
			const it = (await api.answers({ species_id: b.species_id, limit: 20 })).items.find((i) => i.answer.review_id === b.review_id);
			await api.undoReview(b.review_id);
			const said = it?.answer.said;
			last = {
				lead: `Review asks about the ${b.common_name} again.`,
				rest: 'Its recording is under To check.',
				// (The same answer, given again, sets the bird aside as before. An answer that named another bird isn't given again from here.)
				undo: it && said && said !== 'yes' && said !== 'unsure' && said !== 'different' ? () => api.review(it.id, 'no', requestId(), { reason: said === 'no' ? undefined : said, question: true }) : null
			};
			await load();
		});

	/** When a bird was heard, and how often people near the station report it then. */
	function heard(b: AsideBird): string {
		const times = b.detections === 1 ? 'once' : b.detections === 2 ? 'twice' : `${b.detections} times`;
		const when = b.first_date === b.last_date ? onDay(shortDate(b.last_date)) : `${shortDate(b.first_date)} to ${shortDate(b.last_date)}`;
		return `Heard ${times}, ${when}, when people near you ${reported(b.likely_then)}${outOf100(b.likely_then)}`;
	}
</script>

<svelte:head><title>Set aside · Review · Wrennie</title></svelte:head>

{#snippet lede()}Heard in the last {days} days, but unlikely here right now. There’s nothing you have to do.{/snippet}

<ReviewTop {lede} />

{#if last}
	<div class="done" role="status">
		<span class="done-mark"><Icon name="check" size={18} weight={2.25} /></span>
		<span class="done-text"><strong>{last.lead}</strong>{#if last.rest}{' '}{last.rest}{/if}</span>
		{#if last.undo}<button class="btn btn-line sm" type="button" onclick={undo} disabled={busy} title="Take that back (Z)"><Icon name="undo" size={15} />Undo</button>{/if}
	</div>
{/if}
{#if error}<p class="form-error" role="alert">{error}</p>{/if}

{#if !data}
	{#if !error}<div class="skeleton wait" aria-hidden="true"></div>{/if}
{:else}
	{#if data.items.length}
		<section class="card panel" aria-label="Set aside as unlikely here">
			<ul class="rows">
				{#each data.items as b (b.species_id)}
					<li class="row">
						<BirdArt sci={b.sci_name} size={52} radius={14} />
						<span class="row-text">
							<a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a>
							<small>{heard(b)}</small>
						</span>
						<span class="row-acts">
							<PlayButton
								clip={b.play ? { src: `/api/v2/clips/${b.play}`, title: b.common_name, sub: 'Its clearest recording', sci: b.sci_name, detection: b.play } : null}
								label="the clearest recording of the {b.common_name}"
							/>
							<button class="btn btn-line sm" type="button" onclick={() => wasHere(b)} disabled={busy} aria-label="It was here: {b.common_name}">It was here</button>
						</span>
					</li>
				{/each}
			</ul>
		</section>
		<p class="foot">
			BirdNET can be very sure of a sound and still be wrong. If you did see one of these, “It was here” counts it, now and for the next
			{plural(data.season_days, 'day')}.
			{#if auth.can('admin')}<a href="/station/settings/detection#which-birds-count">Which birds count</a> sets where the line is.{/if}
		</p>
	{:else}
		<section class="card none">
			<p>Nothing was set aside in the last {days} days: every bird heard clearly was likely enough here to count, or to ask you about.</p>
		</section>
	{/if}

	{#if dropped.length}
		<section class="card panel said-no" aria-labelledby="no-title">
			<div class="panel-top">
				<h2 class="section-title" id="no-title">Set aside after your answers</h2>
				<p>
					You said no to each recording Review played of {dropped.length === 1 ? 'this bird' : 'these'}, so nothing of {dropped.length === 1 ? 'it' : 'them'} counts for now.
					Wrennie asks again only if a clearly better recording comes.
				</p>
			</div>
			<ul class="rows">
				{#each dropped as b (b.species_id)}
					<li class="row">
						<BirdArt sci={b.sci_name} size={44} radius={12} />
						<span class="row-text">
							<a class="bird-name" href="/birds/{b.species_id}">{b.common_name}</a>
							<small>You said no to {plural(b.nos, 'recording')} of it</small>
						</span>
						<span class="row-acts">
							<a class="btn btn-quiet sm" href="/review/answers?bird={b.species_id}" aria-label="Your answers about the {b.common_name}">Your answers</a>
							<button class="btn btn-line sm" type="button" onclick={() => again(b)} disabled={busy} aria-label="Ask me again about the {b.common_name}">Ask me again</button>
						</span>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
{/if}

<style>
	.wait {
		height: 240px;
		max-width: 860px;
		border-radius: var(--radius-lg);
	}
	/* What was just done, with the way back. */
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
	.panel {
		display: flex;
		flex-direction: column;
		gap: 12px;
		max-width: 860px;
		padding: 8px 24px;
	}
	.said-no {
		margin-top: 28px;
		padding: 20px 24px 8px;
	}
	.panel-top p {
		max-width: 68ch;
		margin-top: 4px;
		font-size: 14.5px;
		line-height: 1.45;
		color: var(--ink-2);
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
		padding: 12px 0;
		border-top: 1px solid var(--line);
	}
	.row:first-child {
		border-top: 0;
	}
	.row-text {
		display: flex;
		flex: 1 1 220px;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.row-text .bird-name {
		width: fit-content;
		max-width: 100%;
		font-size: 17px;
	}
	.row-text .bird-name:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.row-text small {
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.row-acts {
		display: flex;
		align-items: center;
		flex: none;
		gap: 8px;
	}
	.foot {
		max-width: 72ch;
		margin: 14px 4px 0;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.foot a {
		color: var(--moss-ink);
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.none {
		max-width: 860px;
		padding: 22px 24px;
		color: var(--ink-2);
	}
	@media (pointer: coarse) {
		.row-acts .btn {
			min-height: 44px;
		}
		.row-acts :global(.play-button) {
			width: 44px;
			height: 44px;
		}
	}
	@media (max-width: 760px) {
		.panel {
			padding: 4px 16px;
		}
		.said-no {
			padding: 16px 16px 4px;
		}
		.done {
			align-items: flex-start;
		}
		.row {
			flex-wrap: wrap;
		}
		.row-acts {
			flex: 1 1 100%;
			padding-left: 66px;
		}
	}
</style>
