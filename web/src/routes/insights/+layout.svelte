<script lang="ts">
	/**
	 * Every Insights page: the tabs across the top, then the page. The few things all of them
	 * share (how parts sit side by side, how a table is set) are styled here once.
	 */
	import InsightsTabs from '$components/insights/InsightsTabs.svelte';

	let { children } = $props();
</script>

<div class="insights">
	<InsightsTabs />
	{@render children()}
</div>

<style>
	/* The parts of a page, one under the other: closer together inside a group, further apart
	   where a new group begins (.page-section). */
	.insights :global(.flow > * + *) {
		margin-top: 20px;
	}
	.insights :global(.flow > .page-section) {
		margin-top: 40px;
	}
	/* Two parts side by side on a wide screen, one under the other on a narrow one. */
	.insights :global(.side-by-side) {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 20px;
		align-items: start;
	}
	.insights :global(.side-by-side.main-first) {
		grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
	}
	@media (max-width: 1000px) {
		.insights :global(.side-by-side),
		.insights :global(.side-by-side.main-first) {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	/* A panel's heading with a line under it saying what the chart shows. */
	.insights :global(.panel-head > div:first-child) {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	/* A number that is the point of its panel, with the words that say what it is. */
	.insights :global(.big) {
		display: flex;
		align-items: baseline;
		gap: 8px;
		white-space: nowrap;
	}
	/* What couldn't be loaded, or isn't there yet: said in a sentence. */
	.insights :global(.say-so) {
		max-width: 68ch;
		padding: 22px 24px;
		font-size: 15.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.insights :global(.say-so h2) {
		margin-bottom: 6px;
		color: var(--ink);
	}

	/* Tables: every column starts under the start of its heading, numbers too, and a number
	   says what it counts. */
	.insights :global(table.plain) {
		width: 100%;
		border-collapse: collapse;
		font-size: 14.5px;
	}
	.insights :global(table.plain th),
	.insights :global(table.plain td) {
		padding: 10px 18px 10px 0;
		border-top: 1px solid var(--line);
		font-weight: 400;
		text-align: left;
		vertical-align: middle;
	}
	.insights :global(table.plain th:last-child),
	.insights :global(table.plain td:last-child) {
		padding-right: 0;
	}
	.insights :global(table.plain thead th) {
		padding-top: 0;
		padding-bottom: 8px;
		border-top: 0;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.insights :global(table.plain a) {
		color: var(--ink);
	}
	.insights :global(table.plain a:hover) {
		color: var(--moss-ink);
	}
	.insights :global(table.plain .quiet) {
		color: var(--ink-3);
	}
	/* On a phone a table keeps to the width of the screen: its headings may run to two lines. */
	@media (max-width: 640px) {
		.insights :global(table.plain) {
			font-size: 14px;
		}
		.insights :global(table.plain th),
		.insights :global(table.plain td) {
			padding-right: 10px;
		}
		.insights :global(table.plain thead th) {
			white-space: normal;
			vertical-align: bottom;
		}
	}

	/* A list of birds, one to a line: the photo, the name with a line under it, and what there is
	   to say at the end. */
	.insights :global(.bird-list) {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.insights :global(.bird-list > * + *) {
		border-top: 1px solid var(--line);
	}
	.insights :global(.bird-line) {
		display: flex;
		align-items: center;
		gap: 12px;
		min-height: 56px;
		padding: 8px 0;
		color: var(--ink);
	}
	.insights :global(.bird-line .who) {
		display: flex;
		flex-direction: column;
		flex: 1 1 auto;
		min-width: 0;
	}
	.insights :global(.bird-line .bird-name) {
		font-size: 16.5px;
		line-height: 1.25;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.insights :global(.bird-line .note) {
		font-size: 13px;
		color: var(--ink-3);
	}
	.insights :global(.bird-line .tail) {
		flex: none;
		font-size: 13.5px;
		color: var(--ink-2);
		text-align: right;
	}
	.insights :global(a.bird-line:hover .bird-name) {
		color: var(--moss-ink);
	}
	/* On a phone a bird's name runs to a second line rather than being cut short. */
	@media (max-width: 640px) {
		.insights :global(.bird-line .bird-name) {
			overflow: visible;
			white-space: normal;
		}
	}
</style>
