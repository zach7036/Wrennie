<script lang="ts">
	/**
	 * How much quieter or busier the yard was in each kind of weather, as bars either side of
	 * "usual". The thin line through a bar is the range the answer likely lies in; a result that
	 * can't be told from usual is drawn faint and says so in words.
	 */
	import { number, plural } from '$lib/format';
	import type { EffectBin } from '$lib/insights';
	import { tips } from '$lib/tip';

	let { bins, compact = false }: { bins: EffectBin[]; /** For a small place: narrower labels, no scale under the bars. */ compact?: boolean } = $props();
	const reach = $derived(Math.max(0.3, ...bins.flatMap((b) => [Math.abs(b.low ?? 0), Math.abs(b.high ?? 0), Math.abs(b.change ?? 0)])));
	const pos = (v: number) => 50 + (v / reach) * 50;
	const pct = (v: number) => `${Math.abs(Math.round(v * 100))}% ${v < 0 ? 'quieter' : 'busier'}`;
	const range = (b: EffectBin) => (b.low === null || b.high === null ? '' : `, likely between ${Math.round(b.low * 100)}% and ${Math.round(b.high * 100)}%`);
	const told = (b: EffectBin) =>
		b.change === null || b.verdict === 'not_enough' ? 'Not enough to tell yet' : b.verdict === 'no_difference' ? 'No clear difference' : pct(b.change);
</script>

<div class="effects" class:compact>
	{#each bins as b (b.key)}
		<div
			class="effect"
			class:muted={b.verdict === 'not_enough' || b.verdict === 'no_difference'}
			use:tips
			data-tip={`${told(b)}${b.verdict === 'quieter' || b.verdict === 'busier' ? range(b) : ''}\n${b.label}: ${number(b.hours)} hours${b.days ? ` on ${plural(b.days, 'day')}` : ''} compared`}
		>
			<span class="label">{b.label}{#if b.hint}<span class="hint">{b.hint}</span>{/if}</span>
			<span class="track" aria-hidden="true">
				<span class="zero"></span>
				{#if b.change !== null}
					<span class="bar" class:down={b.change < 0} style:left="{pos(Math.min(0, b.change))}%" style:width="{Math.abs(pos(b.change) - 50)}%"></span>
					{#if b.low !== null && b.high !== null}
						<span class="range" style:left="{pos(Math.min(b.low, b.high))}%" style:width="{pos(Math.max(b.low, b.high)) - pos(Math.min(b.low, b.high))}%"></span>
					{/if}
				{/if}
			</span>
			<span class="value">{told(b)}</span>
		</div>
	{/each}
	{#if !compact}
		<div class="effect scale" aria-hidden="true"><span></span><span class="ends"><span>Quieter</span><span>Usual</span><span>Busier</span></span><span></span></div>
	{/if}
</div>

<style>
	.effects {
		display: flex;
		flex-direction: column;
		gap: 10px;
		--label: 190px;
		--value: 150px;
	}
	.effects.compact {
		--label: 96px;
		--value: 128px;
		gap: 8px;
	}
	.effect {
		display: grid;
		grid-template-columns: var(--label) minmax(0, 1fr) var(--value);
		gap: 14px;
		align-items: center;
		font-size: 14px;
	}
	.label {
		display: flex;
		flex-direction: column;
		font-weight: 600;
		line-height: 1.25;
	}
	.hint {
		font-size: 12.5px;
		font-weight: 400;
		color: var(--ink-3);
	}
	.track {
		position: relative;
		height: 20px;
	}
	.zero {
		position: absolute;
		left: 50%;
		top: -3px;
		bottom: -3px;
		width: 1px;
		background: var(--line-2);
	}
	.bar {
		position: absolute;
		top: 4px;
		height: 12px;
		border-radius: 3px;
		background: var(--moss);
	}
	.bar.down {
		background: var(--ember);
	}
	.range {
		position: absolute;
		top: 9.5px;
		height: 1px;
		background: var(--ink);
	}
	.range::before,
	.range::after {
		content: '';
		position: absolute;
		top: -3px;
		width: 1px;
		height: 7px;
		background: var(--ink);
	}
	.range::after {
		right: 0;
	}
	.muted .bar {
		background: var(--line-2);
	}
	.muted .range {
		opacity: 0.5;
	}
	.value {
		font-size: 14px;
		font-weight: 600;
	}
	.muted .value {
		font-size: 13px;
		font-weight: 400;
		color: var(--ink-3);
	}
	.scale {
		font-size: 12px;
		color: var(--ink-3);
	}
	.ends {
		display: grid;
		grid-template-columns: 1fr auto 1fr;
	}
	.ends span:last-child {
		text-align: right;
	}
	@media (max-width: 700px) {
		.effects,
		.effects.compact {
			--label: 96px;
			--value: 104px;
		}
		.effect {
			gap: 10px;
			font-size: 13px;
		}
		.value {
			font-size: 13px;
		}
		.muted .value {
			font-size: 12px;
		}
		/* The bars are too short here for three words under them: each row says its own in words. */
		.scale {
			display: none;
		}
	}
</style>
