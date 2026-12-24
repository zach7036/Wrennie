<script lang="ts">
	/**
	 * How sure the model was, as five little bars and (where there is room) a word for it. Pointing
	 * at it says the score itself, at once: the number behind the word.
	 */
	import { confidenceBars, fixed } from '$lib/format';
	import { tips } from '$lib/tip';

	let { conf, word = '', size = 'md' }: { conf: number; word?: string; size?: 'sm' | 'md' } = $props();
	const bars = $derived(confidenceBars(conf));
	const heights = $derived(size === 'sm' ? [5, 6.5, 8, 9.5, 11] : [5, 7, 9, 11, 13]);
</script>

<span class="meter" use:tips data-tip={`${fixed(conf, 2)}\nThe BirdNET model’s score, out of 1.00`}>
	<span class="bars" aria-hidden="true">
		{#each heights as h, i (i)}
			<span style:height="{h}px" class:on={i < bars}></span>
		{/each}
	</span>
	{#if word}<span class="word">{word}</span>{:else}<span class="visually-hidden">{bars} of 5</span>{/if}<span class="visually-hidden">, score {fixed(conf, 2)}</span>
</span>

<style>
	.meter {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.bars {
		display: inline-flex;
		align-items: flex-end;
		gap: 2px;
	}
	.bars span {
		width: 3.5px;
		border-radius: 1px;
		background: var(--line-2);
	}
	.bars span.on {
		background: var(--moss);
	}
	.word {
		font-size: 13px;
		color: var(--ink-2);
		white-space: nowrap;
	}
</style>
