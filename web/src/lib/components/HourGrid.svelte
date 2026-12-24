<script lang="ts">
	/**
	 * The day as a grid: a row for each bird, a column for each hour, each square as deep a green
	 * as the bird was heard often in that hour (the heatmap BirdNET-Pi had, in Wrennie's hand).
	 * It is a real table, with the count written in every square that has one, so nothing is said
	 * by colour alone; hovering a square says it in words.
	 */
	import BirdArt from './BirdArt.svelte';
	import { hourLabel, number, plural } from '$lib/format';

	type Bird = { species_id: number; sci_name: string; common_name: string; events: number; hours: number[] };

	let {
		birds,
		current = -1,
		sunrise = null,
		sunset = null
	}: {
		birds: Bird[];
		/** The hour it is now (0 to 23) when the day is today: the hours after it haven't happened. */
		current?: number;
		/** The hours the sun rises and sets in (as fractions of the day's hours), for shading the night. */
		sunrise?: number | null;
		sunset?: number | null;
	} = $props();

	const HOURS = Array.from({ length: 24 }, (_, h) => h);
	// The deepest green goes to the busiest hour any bird had, and the steps between follow the
	// square root, so a night of thrush calls doesn't wash every other square out. There are four
	// greens, the same four every heatmap in the app is drawn in.
	const peak = $derived(Math.max(1, ...birds.flatMap((b) => b.hours)));
	const level = (n: number) => (n <= 0 ? 0 : Math.max(1, Math.min(4, Math.ceil(Math.sqrt(n / peak) * 4))));
	const night = (h: number) => (sunrise !== null && h + 1 <= sunrise) || (sunset !== null && h >= Math.ceil(sunset));
	const span = (h: number) => `${hourLabel(h)} to ${hourLabel(h + 1)}`;

	let tip = $state<{ x: number; y: number; below: boolean; n: number; name: string; hour: number } | null>(null);
	let tipEl = $state<HTMLDivElement | null>(null);
	let nudge = $state(0);
	let wrap = $state<HTMLDivElement | null>(null);
	let scroller = $state<HTMLDivElement | null>(null);

	// On a narrow screen the grid scrolls sideways: it opens a couple of hours before sunrise, where
	// most days begin, with the night a swipe away.
	let opened = false;
	$effect(() => {
		const el = scroller;
		if (!el || opened || sunrise === null || el.scrollWidth <= el.clientWidth + 1) return;
		opened = true;
		const first = el.querySelector<HTMLElement>('tbody td');
		if (first) el.scrollLeft = Math.max(0, Math.floor(sunrise) - 2) * (first.offsetWidth + 2);
	});

	function over(e: PointerEvent, bird: Bird, hour: number) {
		const box = wrap?.getBoundingClientRect();
		const cell = (e.currentTarget as HTMLElement).getBoundingClientRect();
		if (!box) return;
		// The words sit above the square, or below it where the top of the grid leaves no room.
		const below = cell.top - box.top < 64;
		tip = { x: cell.left + cell.width / 2 - box.left, y: (below ? cell.bottom : cell.top) - box.top, below, n: bird.hours[hour], name: bird.common_name, hour };
	}

	// ...and are kept inside the grid's own width, beside its first and last hours.
	$effect(() => {
		if (!tip || !tipEl || !wrap) return;
		const half = tipEl.offsetWidth / 2 + 6;
		nudge = Math.min(wrap.clientWidth - half, Math.max(half, tip.x)) - tip.x;
	});
</script>

<div class="hour-grid" bind:this={wrap}>
	<!-- (On a narrow screen the grid scrolls sideways, so the keyboard has to be able to reach it.) -->
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<div class="scroll" bind:this={scroller} role="region" aria-label="Heard today, hour by hour" tabindex="0" onpointerleave={() => (tip = null)} onscroll={() => (tip = null)}>
		<table>
			<caption class="visually-hidden">Detections of each bird in each hour of the day</caption>
			<thead>
				<tr>
					<th scope="col" class="bird-col">Bird</th>
					{#each HOURS as h (h)}
						<th scope="col" class="hour-col" class:now={h === current}>
							<span class="visually-hidden">{span(h)}{h === current ? ' (now)' : ''}</span>
							{#if h % 3 === 0}<span class="tick mono" aria-hidden="true">{hourLabel(h)}</span>{/if}
						</th>
					{/each}
					<th scope="col" class="total-col">Total</th>
				</tr>
			</thead>
			<tbody>
				{#each birds as bird (bird.species_id)}
					<tr>
						<th scope="row" class="bird-col">
							<a href="/birds/{bird.species_id}">
								<BirdArt sci={bird.sci_name} size={28} radius={8} />
								<span class="nm bird-name">{bird.common_name}</span>
							</a>
						</th>
						{#each bird.hours as n, h (h)}
							<td class="l{level(n)}" class:night={night(h)} class:later={current >= 0 && h > current} onpointerenter={(e) => over(e, bird, h)}>
								{#if n > 0}<span class="n mono">{n}</span>{:else}<span class="visually-hidden">0</span>{/if}
							</td>
						{/each}
						<td class="total-col mono">{number(bird.events)}</td>
					</tr>
				{/each}
			</tbody>
		</table>
	</div>
	{#if tip}
		<div class="tip" class:below={tip.below} bind:this={tipEl} style:left="{tip.x + nudge}px" style:top="{tip.y}px" aria-hidden="true">
			<strong>{tip.n ? plural(tip.n, 'detection') : 'Not heard'}</strong>
			<span>{tip.name} · {span(tip.hour)}</span>
		</div>
	{/if}
	<div class="legend" aria-hidden="true">
		<span>Detections each hour</span>
		<span class="scale">Fewer{#each [1, 2, 3, 4] as l (l)}<i class="l{l}"></i>{/each}More</span>
	</div>
</div>

<style>
	.hour-grid {
		position: relative;
		container-type: inline-size;
	}
	.scroll {
		overflow-x: auto;
		overflow-y: hidden;
		border-radius: 20px 20px 0 0;
	}
	.scroll:focus-visible {
		outline: 2px solid var(--moss);
		outline-offset: -2px;
	}
	table {
		width: 100%;
		min-width: 640px;
		border-collapse: separate;
		border-spacing: 2px;
		table-layout: fixed;
		padding: 10px 18px 6px 10px;
	}
	th,
	td {
		padding: 0;
		font-weight: 400;
	}
	thead th {
		height: 30px;
		vertical-align: bottom;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
		text-align: left;
	}
	/* (A plain width: in a table laid out by its first row, one worked out from a share is ignored.) */
	.bird-col {
		width: 240px;
		padding-left: 10px;
	}
	thead .bird-col,
	thead .total-col {
		padding-bottom: 8px;
	}
	thead .total-col {
		font-size: 12.5px;
	}
	.hour-col {
		position: relative;
	}
	.tick {
		position: absolute;
		left: 0;
		bottom: 8px;
		font-size: 11.5px;
		font-weight: 500;
		white-space: nowrap;
	}
	/* The total starts under its heading, as every column does. */
	.total-col {
		width: 56px;
		padding-left: 12px;
		text-align: left;
		font-size: 14px;
	}
	/* Where the grid scrolls sideways (a phone), each bird's name stays put while its hours pass. */
	tbody .bird-col,
	thead .bird-col {
		position: sticky;
		left: 0;
		z-index: 1;
		background: var(--surface);
	}
	tbody th a {
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		color: var(--ink);
	}
	tbody th a:hover .nm {
		text-decoration: underline;
	}
	.nm {
		font-size: 15.5px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* One green in four steps, from the heatmap's own colours, which have their dark-theme
	   counterparts. A number written on a square reads clearly on each (4.5 to 1 or better, in
	   both themes): the page's ink on the two lighter greens, the card's own colour on the two
	   deeper ones. */
	td {
		height: 30px;
		border-radius: 5px;
		background: var(--heat-0);
		text-align: center;
		vertical-align: middle;
	}
	/* (The night's own shade over an empty square: darker in either theme.) */
	td.l0.night {
		background: linear-gradient(var(--night), var(--night)), var(--heat-0);
	}
	td.later.l0 {
		background: transparent;
		box-shadow: inset 0 0 0 1px var(--line);
	}
	td.l1,
	.scale .l1 {
		background: var(--heat-1);
	}
	td.l2,
	.scale .l2 {
		background: var(--heat-2);
	}
	td.l3,
	.scale .l3 {
		background: var(--heat-3);
	}
	td.l4,
	.scale .l4 {
		background: var(--heat-4);
	}
	/* The hour it is now: a mark under its heading, and nothing drawn over the squares themselves. */
	thead th.now::after {
		content: '';
		position: absolute;
		left: 1px;
		right: 1px;
		bottom: 0;
		height: 3px;
		border-radius: 2px;
		background: var(--ember);
	}
	td:not(.total-col):hover {
		outline: 2px solid var(--ink);
		outline-offset: 0;
	}
	td.total-col {
		background: none;
		border-radius: 0;
		color: var(--ink-2);
	}
	.n {
		font-size: 10.5px;
		line-height: 1;
		color: var(--ink);
	}
	.l3 .n,
	.l4 .n {
		color: var(--surface);
	}
	.tip {
		position: absolute;
		z-index: 5;
		transform: translate(-50%, calc(-100% - 8px));
		display: flex;
		flex-direction: column;
		gap: 1px;
		padding: 7px 10px;
		border-radius: 10px;
		background: var(--ink);
		color: var(--paper);
		font-size: 12px;
		line-height: 1.3;
		white-space: nowrap;
		pointer-events: none;
		box-shadow: var(--shadow);
	}
	.tip.below {
		transform: translate(-50%, 8px);
	}
	.tip strong {
		font-size: 13px;
	}
	.tip span {
		opacity: 0.82;
	}
	.legend {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		flex-wrap: wrap;
		padding: 8px 20px 14px;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.scale {
		display: inline-flex;
		align-items: center;
		gap: 3px;
	}
	.scale i {
		width: 16px;
		height: 12px;
		border-radius: 3px;
	}
	.scale i:first-of-type {
		margin-left: 5px;
	}
	.scale i:last-of-type {
		margin-right: 5px;
	}
	/* Narrow squares have no room for their counts: the depth of the green and the words on
	   hovering say them, and the list beside this grid has them all. */
	@container (max-width: 700px) {
		.n {
			display: none;
		}
		.bird-col {
			width: 144px;
		}
		/* (A long name takes a second line here rather than being cut short.) */
		.nm {
			display: -webkit-box;
			-webkit-box-orient: vertical;
			-webkit-line-clamp: 2;
			line-clamp: 2;
			font-size: 13.5px;
			line-height: 1.08;
			text-align: left;
			white-space: normal;
		}
	}
</style>
