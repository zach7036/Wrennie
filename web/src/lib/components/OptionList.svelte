<script lang="ts" generics="T extends string | number">
	/**
	 * One choice among a few, where each needs a line to say what it means: the choices one under
	 * another, each saying what choosing it does, the chosen one marked.
	 */
	import type { Snippet } from 'svelte';

	let {
		name,
		label,
		labelledby,
		options,
		value = $bindable(),
		disabled = false,
		onchange,
		detail
	}: {
		/** The radio group's name: one to a page. */
		name: string;
		label?: string;
		labelledby?: string;
		options: { value: T; title: string; text?: string }[];
		value: T;
		disabled?: boolean;
		onchange?: (value: T) => void;
		/** More about one of the choices, under its line. */
		detail?: Snippet<[T]>;
	} = $props();
</script>

<div class="options" role="radiogroup" aria-label={label} aria-labelledby={labelledby}>
	{#each options as o (o.value)}
		<label class="option" class:on={value === o.value}>
			<input type="radio" {name} value={o.value} bind:group={value} {disabled} onchange={() => onchange?.(o.value)} />
			<span class="text">
				<span class="title">{o.title}</span>
				{#if o.text}<span class="hint">{o.text}</span>{/if}
				{#if detail}{@render detail(o.value)}{/if}
			</span>
		</label>
	{/each}
</div>

<style>
	.options {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.option {
		display: flex;
		align-items: flex-start;
		gap: 14px;
		padding: 13px 22px;
		border-top: 1px solid var(--line);
		cursor: pointer;
	}
	.option:first-child {
		border-top: 0;
	}
	.option.on {
		background: color-mix(in oklab, var(--moss-soft) 60%, var(--surface));
	}
	input {
		flex: none;
		width: 18px;
		height: 18px;
		margin: 2px 0 0;
		accent-color: var(--moss);
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.title {
		font-size: 15px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
		color: var(--ink);
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	@media (max-width: 600px) {
		.option {
			padding: 13px 16px;
		}
	}
</style>
