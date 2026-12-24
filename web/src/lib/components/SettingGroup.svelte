<script lang="ts">
	/**
	 * A group of settings in one card: a quiet label, a line about the group when it needs one, then
	 * its settings as rows (SettingRow, OptionList), a hairline between them. Anything else in it
	 * stands in a child with the class "block". A group that is rarely needed, or risky, is drawn
	 * quieter, without the card's ground.
	 */
	import type { Snippet } from 'svelte';

	let {
		title,
		lead = '',
		id,
		titleId,
		quiet = false,
		intro,
		children
	}: {
		title: string;
		lead?: string;
		/** The card's own id, for a link to this part of the page. */
		id?: string;
		/** The heading's id, where links already point at that. */
		titleId?: string;
		quiet?: boolean;
		/** The line about the group, when it needs a link or more than words. */
		intro?: Snippet;
		children: Snippet;
	} = $props();

	const uid = $props.id();
	const heading = $derived(titleId ?? `${uid}-title`);
</script>

<section class="card group" class:quiet {id} aria-labelledby={heading}>
	<header>
		<h2 id={heading}>{title}</h2>
		{#if intro}<p>{@render intro()}</p>{:else if lead}<p>{lead}</p>{/if}
	</header>
	{@render children()}
</section>

<style>
	.group {
		min-width: 0;
		/* (A chosen row is tinted edge to edge: the card's corners cut it.) */
		overflow: hidden;
	}
	.group.quiet {
		background: transparent;
	}
	header {
		padding: 18px 22px 8px;
	}
	h2 {
		font-size: 12.5px;
		font-weight: 600;
		line-height: 1.3;
		letter-spacing: 0.01em;
		color: var(--ink-3);
	}
	header p {
		max-width: 70ch;
		margin-top: 6px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	header p :global(a) {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.group > :global(*) {
		border-top: 1px solid var(--line);
	}
	.group > header,
	.group > header + :global(*) {
		border-top: 0;
	}
	.group > :global(.block) {
		padding: 14px 22px 16px;
	}
	@media (max-width: 600px) {
		/* (The shared small button is 36 px high: on a phone, anything pressed in a group is a full 44.) */
		.group :global(.btn.sm) {
			min-height: 44px;
		}
		header {
			padding: 16px 16px 6px;
		}
		.group > :global(.block) {
			padding: 12px 16px 14px;
		}
	}
</style>
