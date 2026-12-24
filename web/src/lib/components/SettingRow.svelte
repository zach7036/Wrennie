<script lang="ts">
	/**
	 * One setting: its name, a line saying what it does in plain words, and its control at the end
	 * (a switch, a choice, a field). What belongs to the setting but needs more room (a list, a
	 * preview, what a change will do) goes under it.
	 */
	import type { Snippet } from 'svelte';
	import Icon, { type IconName } from './Icon.svelte';

	let {
		title,
		hint = '',
		icon,
		id,
		label = false,
		control = 'pick',
		note,
		children,
		below,
		change = '',
		error = null
	}: {
		title: string;
		hint?: string;
		icon?: IconName;
		id?: string;
		/** Make the whole row its control's label: for a row with one switch, choice or field. */
		label?: boolean;
		/**
		 * Where the control stands. A switch stays at the end of the row; a pick (a choice, a button)
		 * goes under the words on a phone; a wide one (a field to type in, a slider) is always under them.
		 */
		control?: 'switch' | 'pick' | 'wide';
		/** The line under the name, when it needs a link or more than words. */
		note?: Snippet;
		children?: Snippet;
		below?: Snippet;
		/** What saving will do, in plain words, while the setting differs from what is in force. */
		change?: string;
		/** What the station said was wrong with it. */
		error?: string | null;
	} = $props();
</script>

<div class="setting" {id}>
	<svelte:element this={label ? 'label' : 'div'} class="line c-{control}" class:with-icon={!!icon}>
		{#if icon}<span class="icon-tile"><Icon name={icon} size={20} /></span>{/if}
		<span class="text">
			<span class="title">{title}</span>
			{#if note}<span class="hint">{@render note()}</span>{:else if hint}<span class="hint">{hint}</span>{/if}
		</span>
		{#if children}<span class="end">{@render children()}</span>{/if}
	</svelte:element>
	{#if below || change || error}
		<div class="below" class:with-icon={!!icon}>
			{#if error}<p class="form-error">{error}</p>{/if}
			{#if below}{@render below()}{/if}
			{#if change}<p class="change"><strong>When you save:</strong> {change}</p>{/if}
		</div>
	{/if}
</div>

<style>
	.setting {
		min-width: 0;
	}
	.line {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px 16px;
		padding: 14px 22px;
	}
	.line.with-icon {
		grid-template-columns: 40px minmax(0, 1fr) auto;
	}
	label.line.c-switch {
		cursor: pointer;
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
		color: var(--ink-3);
	}
	.end {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 8px 10px;
		min-width: 0;
	}
	/* A field to type in, or a slider: under the words, as wide as they are. */
	.line.c-wide {
		grid-template-columns: minmax(0, 1fr);
	}
	.line.c-wide.with-icon {
		grid-template-columns: 40px minmax(0, 1fr);
	}
	.line.c-wide .end {
		justify-content: flex-start;
	}
	.line.c-wide.with-icon .end {
		grid-column: 2;
	}
	.line.c-wide .end > :global(input),
	.line.c-wide .end > :global(select) {
		flex: 1 1 100%;
		width: 100%;
	}

	/* The controls a row holds, drawn alike wherever they are. */
	.end :global(select),
	.end :global(input:not([type='checkbox']):not([type='radio']):not([type='range'])) {
		height: 40px;
		max-width: 100%;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font-size: 14px;
	}
	.end :global(select) {
		font-weight: 600;
	}
	.end :global(input[type='range']) {
		width: 100%;
		accent-color: var(--moss);
	}

	.below {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 0 22px 16px;
	}
	.below.with-icon {
		padding-left: 78px;
	}
	/* What a change will do, said before it is made. */
	.change {
		padding: 9px 13px;
		border-radius: 12px;
		background: var(--sunken);
		font-size: 13.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.change strong {
		font-weight: 650;
		color: var(--ink);
	}

	@media (max-width: 600px) {
		.line {
			padding: 14px 16px;
		}
		.line.c-pick {
			grid-template-columns: minmax(0, 1fr);
		}
		.line.c-pick.with-icon {
			grid-template-columns: 40px minmax(0, 1fr);
		}
		.line.c-pick .end {
			justify-content: flex-start;
		}
		.line.c-pick.with-icon .end {
			grid-column: 2;
		}
		.line.c-pick .end > :global(select),
		.line.c-pick .end > :global(input:not([type='checkbox']):not([type='radio'])) {
			flex: 1 1 100%;
			width: 100%;
		}
		.end :global(select),
		.end :global(input:not([type='checkbox']):not([type='radio']):not([type='range'])) {
			height: 44px;
		}
		.below,
		.below.with-icon {
			padding: 0 16px 14px;
		}
	}
</style>
