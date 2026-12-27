<script lang="ts">
	/**
	 * Night calls (Research): how many calls each night brought, which nights were big ones, and
	 * who was calling. Many night calls are migrants passing over.
	 */
	import { onMount } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import BarChart from '$components/insights/BarChart.svelte';
	import MoveNote from '$components/insights/MoveNote.svelte';
	import { movedAt } from '$lib/moved';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { number, plural, shortDate } from '$lib/format';
	import { insights, type RhythmTopic } from '$lib/insights';

	let data = $state<RhythmTopic | null>(null);
	let error = $state<string | null>(null);

	onMount(() => {
		insights.rhythm().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const night = $derived(data?.night ?? null);
	const bars = $derived(
		(night?.nights ?? []).map((n) => ({
			label: shortDate(n.date),
			value: n.listening ? n.calls : null,
			tone: (n.big ? 'ember' : 'moss') as 'ember' | 'moss',
			title: `Night of ${shortDate(n.date)}: ${n.listening ? plural(n.calls, 'call') : 'not listening'}${n.big ? ', a big night' : ''}`
		}))
	);
	const mark = $derived(movedAt((night?.nights ?? []).map((n) => n.date)));
	const heard = $derived((night?.nights ?? []).some((n) => n.calls > 0));
</script>

<svelte:head><title>Night calls · Insights · Wrennie</title></svelte:head>

<ResearchTrail title="Night calls" />
<TopicHeader title="Night calls" description="Calls heard after dark, night by night. Many come from migrating birds passing overhead." />

{#if error}
	<p class="card say-so">Couldn’t load the night calls: {error}</p>
{:else if !data || !night}
	<div class="skeleton" style="height: 320px; border-radius: 22px" aria-hidden="true"></div>
{:else if !heard}
	<section class="card say-so">
		<h2 class="section-title">Quiet nights</h2>
		<p>No calls have been heard after dark in the last {plural(night.nights.length, 'night')}. When there are some, they’ll show up here.</p>
	</section>
{:else}
	<div class="side-by-side main-first">
		<section class="panel" aria-labelledby="each-night">
			<div class="panel-head">
				<div>
					<h2 id="each-night">Calls each night</h2>
					<span class="panel-note">The last {night.nights.length} nights, from an hour after sunset to an hour before sunrise</span>
				</div>
			</div>
			<BarChart {bars} {mark} height={170} labelEvery={10} format={(v) => number(v)} label="Calls each night" />
			{#if mark !== null}<MoveNote />{/if}
			{#if night.big_nights.length}
				<p class="key"><span class="swatch" aria-hidden="true"></span>A big night: one of the busiest 10%, with at least 1.5 times the usual number of calls</p>
			{/if}
		</section>
		{#if night.species.length}
			<section class="panel" aria-labelledby="who">
				<div class="panel-head">
					<div><h2 id="who">Who was calling</h2><span class="panel-note">Over the same nights</span></div>
				</div>
				<ul class="bird-list">
					{#each night.species.slice(0, 8) as s (s.species_id)}
						<li>
							<a class="bird-line" href="/birds/{s.species_id}">
								<BirdArt sci={s.sci_name} size={40} radius={11} />
								<span class="who"><span class="bird-name">{s.common_name}</span></span>
								<span class="tail">{plural(s.calls, 'call')}</span>
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}

<style>
	.key {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 12.5px;
		line-height: 1.4;
		color: var(--ink-3);
	}
	.swatch {
		flex: none;
		width: 14px;
		height: 10px;
		border-radius: 3px;
		background: var(--ember);
	}
	.bird-list {
		margin-top: -8px;
	}
</style>
