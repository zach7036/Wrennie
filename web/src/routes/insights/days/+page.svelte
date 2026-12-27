<script lang="ts">
	/**
	 * Busy and quiet days (Research): the days that stood out lately, each beside what was usual
	 * around it. A day the station was off for part of is left out, so an outage never shows as a
	 * quiet day.
	 */
	import { onMount } from 'svelte';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { longDate, number, plural } from '$lib/format';
	import { insights, type TrendsTopic } from '$lib/insights';
	import { tips } from '$lib/tip';

	let data = $state<TrendsTopic | null>(null);
	let error = $state<string | null>(null);

	onMount(() => {
		insights.trends().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const u = $derived(data?.unusual ?? null);
	const most = $derived(Math.max(1, ...[...(u?.busy ?? []), ...(u?.quiet ?? [])].flatMap((d) => [d.detections, d.usual])));
	const sides = $derived(
		u
			? [
					{ title: 'Busy days', days: u.busy, total: u.busy_days, busy: true },
					{ title: 'Quiet days', days: u.quiet, total: u.quiet_days, busy: false }
				]
			: []
	);
</script>

<svelte:head><title>Busy and quiet days · Insights · Wrennie</title></svelte:head>

<ResearchTrail title="Busy and quiet days" />
<TopicHeader title="Busy and quiet days" description={u ? `Days in the last ${u.span} that were much busier or quieter than usual.` : 'Days that were much busier or quieter than usual.'} />

{#if error}
	<p class="card say-so">Couldn’t load the days: {error}</p>
{:else if !data || !u}
	<div class="skeleton" style="height: 320px; border-radius: 22px" aria-hidden="true"></div>
{:else if !u.busy.length && !u.quiet.length}
	<section class="card say-so">
		<h2 class="section-title">No day has stood out</h2>
		<p>A busy day has at least 1.5 times as many detections as the days around it. A quiet day has half as many or fewer. There hasn’t been one of either in the last {u.span} days.</p>
	</section>
{:else}
	<section class="panel">
		{#each sides as side (side.title)}
			<div class="stood-out">
				<h2 class="overline">{side.title}{side.total > side.days.length ? `: the latest ${side.days.length} of ${side.total}` : ''}</h2>
				{#each side.days as d (d.date)}
					<a class="day" href="/journal/{d.date}">
						<span class="date">{longDate(d.date)}</span>
						<span class="scale" aria-hidden="true" use:tips data-tip={`${plural(d.detections, 'detection')}\nUsually ${number(d.usual)}`}>
							<i class:fell={!side.busy} style:width="{(d.detections / most) * 100}%"></i>
							<b style:left="{(d.usual / most) * 100}%"></b>
						</span>
						<span class="counts">{number(d.detections)} detections, usually {number(d.usual)}</span>
					</a>
				{:else}
					<p class="panel-note">None in the last {u.span} days.</p>
				{/each}
			</div>
		{/each}
		<p class="key" aria-hidden="true"><span class="key-bar"></span>Detections that day<span class="key-tick"></span>Usual for the days around it</p>
	</section>
{/if}

<style>
	.stood-out {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.stood-out h2 {
		margin-bottom: 4px;
	}
	.day {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr) minmax(0, 1fr);
		gap: 14px;
		align-items: center;
		min-height: 40px;
		padding: 6px 0;
		border-top: 1px solid var(--line);
		font-size: 14.5px;
		color: var(--ink);
	}
	.day:hover .date {
		color: var(--moss-ink);
	}
	.date {
		font-weight: 600;
	}
	.counts {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	/* That day's detections as a bar, with a mark where the usual falls. */
	.scale {
		position: relative;
		height: 10px;
		border-radius: 3px;
		background: var(--sunken);
	}
	.scale i {
		position: absolute;
		inset: 0 auto 0 0;
		border-radius: 3px;
		background: var(--moss);
	}
	.scale i.fell {
		background: var(--ember);
	}
	.scale b {
		position: absolute;
		top: -4px;
		bottom: -4px;
		width: 2px;
		margin-left: -1px;
		border-radius: 1px;
		background: var(--ink);
	}
	.key {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.key-bar {
		width: 18px;
		height: 8px;
		border-radius: 3px;
		background: var(--moss);
	}
	.key-tick {
		width: 2px;
		height: 14px;
		margin-left: 12px;
		border-radius: 1px;
		background: var(--ink);
	}
	@media (max-width: 860px) {
		.day {
			grid-template-columns: minmax(0, 1fr);
			gap: 2px;
			min-height: 48px;
		}
		.scale,
		.key {
			display: none;
		}
	}
</style>
