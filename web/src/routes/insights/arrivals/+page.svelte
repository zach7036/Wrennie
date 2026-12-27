<script lang="ts">
	/**
	 * Arrival dates (Research): every time a bird arrived in the last twelve months, new to the list
	 * or back after weeks away, beside its arrival the year before.
	 */
	import { onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import ResearchTrail from '$components/insights/ResearchTrail.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { choices } from '$lib/address.svelte';
	import { plural, shortDate } from '$lib/format';
	import { insights, type Arrival, type MigrationTopic } from '$lib/insights';

	const picked = choices({ all: false as boolean });
	let data = $state<MigrationTopic | null>(null);
	let error = $state<string | null>(null);
	const FEW = 16;

	onMount(() => {
		insights.migration().then(
			(v) => (data = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
	});

	const rows = $derived(data ? (picked.value.all ? data.arrival_table : data.arrival_table.slice(0, FEW)) : []);
	const unsure = $derived(rows.some((a) => !a.reliable || (a.last_year && !a.last_year_reliable)));
	/** A day, with its year when that isn't this one. */
	const day = (iso: string) => (data && iso.slice(0, 4) !== data.today.slice(0, 4) ? `${shortDate(iso)}, ${iso.slice(0, 4)}` : shortDate(iso));
	const after = (a: Arrival) => (a.first_ever ? 'First time' : a.away_days ? `${plural(a.away_days, 'day')} away` : '');
	const change = (a: Arrival) => {
		if (a.delta_days === null) return '';
		if (a.delta_days === 0) return 'the same day this time';
		return `${plural(Math.abs(a.delta_days), 'day')} ${a.delta_days < 0 ? 'earlier' : 'later'} this time`;
	};
</script>

<svelte:head><title>Arrival dates · Insights · Wrennie</title></svelte:head>

<ResearchTrail title="Arrival dates" />
<TopicHeader title="Arrival dates" description="When each bird arrived over the last twelve months, compared with about a year earlier." />

{#if error}
	<p class="card say-so">Couldn’t load the arrival dates: {error}</p>
{:else if !data}
	<div class="skeleton" style="height: 420px; border-radius: 22px" aria-hidden="true"></div>
{:else if !data.arrival_table.length}
	<section class="card say-so">
		<h2 class="section-title">No arrivals yet</h2>
		<p>An arrival is a bird’s first time here, or its return after three weeks or more away. Each one will be listed here.</p>
	</section>
{:else}
	<section class="panel">
		<table class="plain">
			<thead>
				<tr><th scope="col">Bird</th><th scope="col">Arrived</th><th scope="col" class="hide-narrow">After</th><th scope="col">About a year before</th></tr>
			</thead>
			<tbody>
				{#each rows as a (a.species_id + a.date)}
					<tr>
						<th scope="row"><a class="bird-name" href="/birds/{a.species_id}">{a.common_name}</a></th>
						<td>{day(a.date)}{a.reliable ? '' : '*'}</td>
						<td class="hide-narrow" class:quiet={!after(a)}>{after(a) || 'A short gap'}</td>
						<td class:quiet={!a.last_year}>
							{#if a.last_year}
								{day(a.last_year)}{a.last_year_reliable ? '' : '*'}{#if change(a)}<span class="change">, {change(a)}</span>{/if}
							{:else}
								{a.first_ever ? 'Not heard before' : 'No arrival then'}
							{/if}
						</td>
					</tr>
				{/each}
			</tbody>
		</table>
		{#if data.arrival_table.length > FEW && !picked.value.all}
			<button class="show-all" type="button" onclick={() => picked.set({ all: true })}>Show all {data.arrival_table.length} arrivals<Icon name="chevDown" size={15} /></button>
		{/if}
		{#if unsure}<p class="panel-note">* The station was off for part of the two weeks before this date, so the bird may have arrived earlier.</p>{/if}
	</section>
{/if}

<style>
	th .bird-name {
		font-size: 16.5px;
	}
	.change {
		color: var(--ink-3);
	}
	.show-all {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
		gap: 6px;
		min-height: 32px;
		padding: 0;
		border: 0;
		background: none;
		color: var(--moss-ink);
		font-size: 13.5px;
		font-weight: 600;
	}
	.show-all:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	@media (max-width: 640px) {
		.hide-narrow {
			display: none;
		}
	}
</style>
