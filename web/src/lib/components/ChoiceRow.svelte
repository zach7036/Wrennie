<script lang="ts" generics="T extends string | null">
	/**
	 * One choice among a few, with what it's for: a label, the options side by side, and a hint.
	 * It is a row of a group of settings (SettingGroup), drawn to the same measures as a SettingRow.
	 */
	let {
		label,
		hint = '',
		options,
		value,
		onchange
	}: {
		label: string;
		hint?: string;
		options: { value: T; label: string }[];
		value: T;
		onchange: (value: T) => void;
	} = $props();
</script>

<div class="choice">
	<span class="text">
		<span class="title">{label}</span>
		{#if hint}<span class="hint">{hint}</span>{/if}
	</span>
	<div class="seg" role="group" aria-label={label}>
		{#each options as o (o.value)}
			<button type="button" class:on={value === o.value} aria-pressed={value === o.value} onclick={() => onchange(o.value)}>{o.label}</button>
		{/each}
	</div>
</div>

<style>
	.choice {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 10px 16px;
		padding: 14px 22px;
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
	.seg {
		justify-self: end;
	}
	@media (max-width: 600px) {
		/* On a phone the choices go under their name, each tall enough for a thumb. */
		.choice {
			grid-template-columns: minmax(0, 1fr);
			padding: 14px 16px;
		}
		/* The choices share the row's whole width, so four of them still stand on one line. */
		.seg {
			display: flex;
			justify-self: stretch;
			/* (Should they ever need a second line, the ground is a rounded box, not a bent pill.) */
			border-radius: 25px;
		}
		.seg button {
			flex: 1 1 auto;
			justify-content: center;
			height: 44px;
			padding: 0 6px;
		}
	}
</style>
