<script lang="ts">
	/** Under a chart with the day of the move marked on it (lib/moved.ts): what the dashed line is. */
	import { shortDate } from '$lib/format';
	import { station } from '$lib/station.svelte';

	const on = $derived(station.info?.moved_on ?? null);
	const thisYear = $derived(on?.slice(0, 4) === station.info?.local_date.slice(0, 4));
</script>

{#if on}
	<p class="move-note">
		<i aria-hidden="true"></i>You moved to Wrennie on {shortDate(on)}{thisYear ? '' : `, ${on.slice(0, 4)}`}. A newer BirdNET model has named the
		birds since then, which may explain a change at this line.
	</p>
{/if}

<style>
	.move-note {
		margin: 8px 0 0;
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	i {
		display: inline-block;
		height: 12px;
		margin-right: 8px;
		border-left: 1.25px dashed var(--ink-3);
		vertical-align: -2px;
	}
</style>
