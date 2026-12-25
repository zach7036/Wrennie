<script lang="ts">
	/**
	 * The detection log: everything the BirdNET model scored highly enough for the station to keep,
	 * newest first, a line each: when, which bird, the score itself (not a word for it), in how
	 * many windows, and whether it counted, with the reason when it didn't. It is where to look
	 * when the question is "what did the station make of that?", as the old app's log was.
	 *
	 * (Live and Today show only what counted. This is the one place that shows the rest beside it.)
	 * New lines arrive as birds are heard; the list can be narrowed to what counted or what didn't.
	 */
	import { onMount } from 'svelte';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import { api, type BirdEvent, type StationSettings } from '$lib/api';
	import { dayWord, fixed, longDate, plural, timeSeconds } from '$lib/format';
	import { live } from '$lib/live.svelte';
	import { oldApp } from '$lib/oldapp';
	import { station } from '$lib/station.svelte';

	const PAGE = 60;
	/** How many lines stay on a page that is left open: past this the oldest go, and "Show earlier detections" brings them back. */
	const MOST = 600;
	type Which = 'all' | 'counted' | 'held';
	const WHICH: { value: Which; label: string }[] = [
		{ value: 'all', label: 'Everything' },
		{ value: 'counted', label: 'Counted' },
		{ value: 'held', label: 'Not counted' }
	];

	const old = $derived(oldApp());
	const tz = $derived(station.tz);
	const today = $derived(station.info?.local_date);
	const which = $derived((WHICH.find((w) => w.value === page.url.searchParams.get('show'))?.value ?? 'all') as Which);

	let items = $state<BirdEvent[]>([]);
	let next = $state<{ ms: number; id: number } | null>(null);
	let loaded = $state(false);
	let loading = $state(false);
	let error = $state<string | null>(null);
	let rules = $state<StationSettings['detection'] | null>(null);
	let asked = 0;
	/** How many lines there is room for: more than the usual once more have been asked for. */
	let room = MOST;

	const query = (w: Which) => ({ counted: w === 'counted' || undefined, held: w === 'held' || undefined });
	const newestFirst = (list: BirdEvent[]) => [...list].sort((a, b) => b.start_utc_ms - a.start_utc_ms || b.id - a.id);

	/** The newest page: all there is on opening, and laid over what is shown when a bird is heard. */
	async function load(fresh: boolean) {
		const mine = ++asked;
		const w = which;
		try {
			const got = await api.events({ limit: PAGE, ...query(w) });
			if (mine !== asked || w !== which) return;
			const seen = new Set(got.items.map((e) => e.id));
			// (Where the newest page doesn't reach what is shown, as after a night asleep, the list starts
			// again from it: what was heard in between would be missing from it otherwise, unsaid.)
			if (fresh || !items.some((e) => seen.has(e.id))) {
				items = got.items;
				next = got.next_before_id && got.next_before_ms ? { ms: got.next_before_ms, id: got.next_before_id } : null;
				room = MOST;
			} else {
				// What was already shown stays (with whatever has changed about it), under what is new.
				items = newestFirst([...got.items, ...items.filter((e) => !seen.has(e.id))]);
				if (items.length > room && !loading) {
					items = items.slice(0, room);
					next = { ms: items[room - 1].start_utc_ms, id: items[room - 1].id };
				}
			}
			error = null;
		} catch (e) {
			if (mine === asked) error = e instanceof Error ? e.message : String(e);
		} finally {
			if (mine === asked) loaded = true;
		}
	}

	async function more() {
		if (!next || loading) return;
		loading = true;
		const w = which;
		const from = next;
		try {
			const got = await api.events({ limit: PAGE, before_ms: from.ms, before_id: from.id, ...query(w) });
			if (w !== which || next !== from) return;
			const seen = new Set(items.map((e) => e.id));
			items = [...items, ...got.items.filter((e) => !seen.has(e.id))];
			room = Math.max(room, items.length);
			next = got.next_before_id && got.next_before_ms ? { ms: got.next_before_ms, id: got.next_before_id } : null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		void which;
		loaded = false;
		items = [];
		next = null;
		load(true);
	});

	onMount(() => {
		api
			.settings()
			.then((s) => (rules = s.detection))
			.catch(() => {});
		let pending: ReturnType<typeof setTimeout> | null = null;
		const off = live.subscribe(() => {
			pending ??= setTimeout(() => {
				pending = null;
				load(false);
			}, 1500);
		});
		// (What is heard too faintly to count isn't announced: a look every half minute finds it.)
		const timer = setInterval(() => load(false), 30_000);
		return () => {
			off();
			clearInterval(timer);
			if (pending) clearTimeout(pending);
		};
	});

	function show(w: Which) {
		goto(w === 'all' ? '/live/log' : `/live/log?show=${w}`, { replaceState: true, keepFocus: true, noScroll: true });
	}

	/** Whether a detection counted, and why, in a few words. */
	function verdict(e: BirdEvent): { counted: boolean; why: string } {
		const f = e.flags;
		if (e.status === 'verified') return { counted: true, why: 'A person listened and said yes' };
		if (f.includes('counted_already')) return { counted: false, why: 'A person named the bird; its own detection counts already' };
		if (e.status === 'rejected') return { counted: false, why: 'A person listened and said no' };
		if (e.status === 'confirmed') {
			if (f.includes('birdnetpi_word')) return { counted: true, why: `${old} counted it` };
			if (f.includes('established')) return { counted: true, why: 'Well known here: one clear detection is enough' };
			// (A line is explained by today's rules only where its own figures bear them out: an
			// older one was judged by the rules of its day.)
			if (rules && e.hits < rules.min_hits) return { counted: true, why: e.max_conf >= rules.single_hit_conf ? `Clear enough once (${fixed(rules.single_hit_conf, 2)} or more)` : 'Counted by the rules in force at the time' };
			return { counted: true, why: `Heard clearly in ${plural(e.hits, 'window')}` };
		}
		if (f.includes('doubted')) return { counted: false, why: 'This bird is left out here' };
		if (f.includes('under_score')) return { counted: false, why: 'Under this bird’s own score to count from' };
		if (f.includes('out_of_range')) return { counted: false, why: 'Set aside: unlikely here at this time of year' };
		if (rules && e.hits < rules.min_hits && e.max_conf < rules.single_hit_conf) return { counted: false, why: `Heard in only ${plural(e.hits, 'window')}, and under ${fixed(rules.single_hit_conf, 2)}` };
		if (f.includes('less_likely')) return { counted: false, why: 'Only possible here now, and new: waits for your yes' };
		return { counted: false, why: 'Too faint or too brief to count by itself' };
	}

	// A heading for each day, however the lines arrive.
	const days = $derived.by(() => {
		const by = new Map<string, BirdEvent[]>();
		for (const e of items) {
			const list = by.get(e.local_date);
			if (list) list.push(e);
			else by.set(e.local_date, [e]);
		}
		return [...by].map(([date, list]) => ({ date, list }));
	});
	const windows = (n: number) => (n === 1 ? 'one three-second window' : `${n} three-second windows`);
</script>

<svelte:head><title>Detection log · Live · Wrennie</title></svelte:head>

<nav class="trail" aria-label="Breadcrumb">
	<a href="/live">Live</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">Detection log</span>
</nav>

<header class="page-top">
	<div>
		<h1 class="page-title">Detection log</h1>
		<p class="lede">
			Everything the BirdNET model has heard, newest first, with its score and whether it counted.
			{#if rules}
				As the station is set now, a bird counts when it scores {fixed(rules.min_conf, 2)} or more. One it doesn’t know yet needs that in {windows(rules.min_hits)}, or {fixed(rules.single_hit_conf, 2)} once. Nothing
				scoring under {fixed(rules.min_conf, 2)} is kept.
			{/if}
		</p>
	</div>
</header>

<div class="pills" role="group" aria-label="Which detections">
	{#each WHICH as w (w.value)}
		<button type="button" class:on={which === w.value} aria-pressed={which === w.value} onclick={() => show(w.value)}>{w.label}</button>
	{/each}
</div>

{#if error && !items.length}
	<p class="card state" role="alert">The log couldn’t be read: {error}</p>
{:else if !loaded}
	<div class="card skeleton" aria-busy="true" aria-label="Reading the log"></div>
{:else if !items.length}
	<p class="card state">
		{which === 'held' ? 'Nothing has been left uncounted.' : which === 'counted' ? 'Nothing has counted yet.' : 'Nothing heard yet. Detections appear here the moment they’re made.'}
	</p>
{:else}
	{#each days as day (day.date)}
		<section class="card day" aria-labelledby="log-{day.date}">
			<h2 class="section-title" id="log-{day.date}" title={longDate(day.date)}>{dayWord(day.date, today)}</h2>
			<div class="table" role="table" aria-label="Detections on {longDate(day.date)}">
				<div class="row head" role="row">
					<span role="columnheader">Time</span>
					<span role="columnheader">Bird</span>
					<span role="columnheader">Score</span>
					<span role="columnheader">Result</span>
					<span role="columnheader" class="visually-hidden">Recording</span>
				</div>
				{#each day.list as e (e.id)}
					{@const v = verdict(e)}
					<div class="row" role="row" class:held={!v.counted}>
						<a class="when mono" role="cell" href="/detections/{e.id}" title="Open this detection">{timeSeconds(e.start_utc_ms, tz)}</a>
						<span class="bird" role="cell">
							<BirdArt sci={e.sci_name} size={32} radius={9} />
							<a class="bird-name" href="/birds/{e.species_id}">{e.common_name}</a>
						</span>
						<span class="score" role="cell">
							<b class="mono">{fixed(e.max_conf, 2)}</b>
							<span>{e.hits > 1 ? `best of ${e.hits} windows, ${fixed(e.mean_conf, 2)} on average` : 'one window'}</span>
						</span>
						<span class="result" role="cell">
							<span class="chip {v.counted ? 'chip-moss' : 'chip-quiet'}">{v.counted ? 'Counted' : 'Not counted'}</span>
							<span class="why">{v.why}</span>
						</span>
						<span class="play" role="cell">
							{#if e.clip}
								<PlayButton
									clip={{ src: e.clip.url, title: e.common_name, sub: timeSeconds(e.start_utc_ms, tz), sci: e.sci_name, detection: e.id }}
									size={34}
									label="{e.common_name} from {timeSeconds(e.start_utc_ms, tz)}"
								/>
							{/if}
						</span>
					</div>
				{/each}
			</div>
		</section>
	{/each}
	{#if next}
		<div class="more">
			<button class="btn btn-line" type="button" onclick={more} disabled={loading}>{loading ? 'Reading…' : 'Show earlier detections'}</button>
		</div>
	{/if}
{/if}

<style>
	.pills {
		margin-bottom: 18px;
	}
	.state {
		padding: 26px 24px;
		color: var(--ink-2);
	}
	.skeleton {
		height: 320px;
	}
	.day {
		padding: 20px 22px 10px;
	}
	.day + .day {
		margin-top: 16px;
	}
	.table {
		margin-top: 8px;
	}
	.row {
		display: grid;
		grid-template-columns: 104px minmax(160px, 1.1fr) minmax(150px, 0.9fr) minmax(220px, 1.5fr) 34px;
		align-items: center;
		gap: 16px;
		min-height: 52px;
		padding: 7px 0;
		border-top: 1px solid var(--line);
	}
	.row.head {
		min-height: 0;
		padding: 0 0 8px;
		border-top: 0;
		font-size: 12px;
		font-weight: 600;
		letter-spacing: 0.02em;
		color: var(--ink-3);
	}
	.when {
		font-size: 13.5px;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.when:hover {
		color: var(--ink);
		text-decoration: underline;
	}
	.bird {
		display: flex;
		align-items: center;
		gap: 11px;
		min-width: 0;
	}
	.bird .bird-name {
		font-size: 15px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.bird .bird-name:hover {
		text-decoration: underline;
	}
	.score {
		display: flex;
		flex-direction: column;
		min-width: 0;
		line-height: 1.3;
	}
	.score b {
		font-size: 15px;
		font-weight: 650;
	}
	.score span {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.result {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
	}
	.result .chip {
		flex: none;
	}
	.why {
		font-size: 13px;
		line-height: 1.35;
		color: var(--ink-2);
	}
	/* What didn't count is the quieter line: the eye finds what did. */
	.row.held .bird-name,
	.row.held .score b {
		color: var(--ink-2);
	}
	.play {
		display: grid;
		place-items: center;
	}
	.more {
		display: flex;
		justify-content: center;
		padding: 20px 0 4px;
	}
	@media (max-width: 899px) {
		.row {
			grid-template-columns: 88px minmax(0, 1fr) 34px;
			grid-template-areas: 'when bird play' 'when score play' 'when result play';
			gap: 3px 12px;
			align-items: start;
			padding: 11px 0;
		}
		.row.head {
			display: none;
		}
		.when {
			grid-area: when;
			padding-top: 7px;
		}
		.bird {
			grid-area: bird;
		}
		.score {
			grid-area: score;
			flex-direction: row;
			align-items: baseline;
			gap: 8px;
			padding-left: 43px;
		}
		.result {
			grid-area: result;
			flex-wrap: wrap;
			gap: 6px 10px;
			padding-left: 43px;
		}
		.play {
			grid-area: play;
			align-self: center;
		}
		.day {
			padding: 18px 16px 6px;
		}
	}
</style>
