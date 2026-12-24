<script lang="ts">
	/**
	 * The year, bird by bird: a row for each bird, a square for each week, stronger in colour the more of that
	 * week's listening days it was heard on. Each row also says, for a screen reader, how many
	 * weeks the bird was heard in.
	 */
	import type { MigrationTopic } from '$lib/insights';
	import { movedIn } from '$lib/moved';
	import MoveNote from './MoveNote.svelte';

	let { calendar, rows }: { calendar: MigrationTopic['calendar']; rows: MigrationTopic['calendar']['rows'] } = $props();
	const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
	const monthCols = MONTHS.map((label, m) => ({ label, col: Math.floor((new Date(Date.UTC(2021, m, 1)).getTime() - Date.UTC(2021, 0, 1)) / (7 * 86400000)) + 2 }));

	/** The week of this year in which another model began to name the birds (not the first: there is nothing to its left). */
	const mark = $derived.by(() => {
		const day = movedIn(calendar.year);
		return day === null || day < 7 ? null : Math.min(51, Math.floor(day / 7));
	});

	/** Five steps: not heard, then a quarter of the week's days at a time. */
	const step = (v: number) => (v <= 0 ? 0 : Math.min(4, Math.ceil(v * 4)));
	const categoryText = { regular: 'Regular', seasonal: 'Seasonal', irregular: 'Now and then', occasional: 'Occasional' };
	const listened = $derived(calendar.weeks_listening.filter((d) => d > 0).length);
	const heardIn = (weeks: (number | null)[]) => weeks.filter((v, w) => calendar.weeks_listening[w] && v !== null && v > 0).length;
</script>

<div class="grid-wrap">
	<div class="grid">
		<span class="corner"></span>
		{#each monthCols as m (m.label)}
			<span class="month" style:grid-column="{m.col} / span 4" aria-hidden="true">{m.label}</span>
		{/each}
		{#each rows as r (r.species_id)}
			<a class="name" href="/birds/{r.species_id}" title={categoryText[r.category]}>
				{r.common_name}<span class="visually-hidden">: heard in {heardIn(r.weeks)} of the {listened} weeks the station listened</span>
			</a>
			{#each r.weeks as v, w (w)}
				{@const on = !!calendar.weeks_listening[w] && v !== null}
				<span
					class="cell"
					class:off={!on}
					class:now={w === calendar.current_week}
					class:moved={w === mark}
					style:background={on ? `var(--heat-${step(v ?? 0)})` : null}
					title="{r.common_name}, week {w + 1}: {on ? `heard on ${Math.round((v ?? 0) * 100)}% of listening days` : 'not listening'}"
				></span>
			{/each}
		{/each}
	</div>
</div>
{#if mark !== null}<MoveNote />{/if}
<div class="legend" aria-hidden="true">
	<span class="steps">
		<span>Not heard</span>
		{#each [0, 1, 2, 3, 4] as s (s)}<i style:background="var(--heat-{s})"></i>{/each}
		<span>Every day of the week</span>
	</span>
	<span><i class="off"></i>Not listening</span>
	{#if calendar.current_week !== null}<span><i class="now"></i>This week</span>{/if}
</div>

<style>
	.grid-wrap {
		overflow-x: auto;
		overflow-y: hidden;
	}
	.grid {
		display: grid;
		grid-template-columns: 180px repeat(52, minmax(9px, 1fr));
		column-gap: 2px;
		row-gap: 3px;
		align-items: center;
		min-width: 700px;
	}
	.corner {
		grid-column: 1;
	}
	.month {
		grid-row: 1;
		font-size: 11px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.name {
		grid-column: 1;
		/* at least 24 px tall, so each name is easy to tap (WCAG 2.2 target size) */
		display: flex;
		align-items: center;
		min-height: 24px;
		padding-right: 10px;
		font-family: var(--serif);
		font-size: 15px;
		font-weight: 500;
		color: var(--ink);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.name:hover {
		color: var(--moss-ink);
	}
	.cell {
		height: 16px;
		border-radius: 3px;
	}
	.off {
		background: repeating-linear-gradient(45deg, var(--surface) 0 2px, var(--line-2) 2px 3.5px);
	}
	.cell.moved {
		position: relative;
	}
	.cell.moved::before {
		content: '';
		position: absolute;
		left: -2px;
		top: -2px;
		bottom: -2px;
		border-left: 1.25px dashed var(--ink-2);
	}
	.cell.now {
		box-shadow: inset 0 0 0 2px var(--ember);
	}
	.legend {
		display: flex;
		align-items: center;
		gap: 8px 22px;
		flex-wrap: wrap;
		margin-top: 12px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.legend span {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.legend i {
		width: 14px;
		height: 12px;
		border-radius: 3px;
	}
	.steps i {
		margin-right: -3px;
	}
	.steps i:last-of-type {
		margin-right: 0;
	}
	.legend i.now {
		box-shadow: inset 0 0 0 2px var(--ember);
	}
</style>
