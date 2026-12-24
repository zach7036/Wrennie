<script lang="ts">
	/**
	 * One detection in a list of Review's (the answers given about a bird): the bird's photo and
	 * name, or under a bird's own row just when it was heard (`title`); a line about it, how sure
	 * BirdNET was, what was said of it, its recording to play, and what can be done with it. A row
	 * can open, under itself, to the recording's picture (to listen closely, and to see what was
	 * heard) and whatever its page puts under that: the answers.
	 */
	import type { Snippet } from 'svelte';
	import BirdArt from './BirdArt.svelte';
	import Meter from './Meter.svelte';
	import PlayButton from './PlayButton.svelte';
	import Spectrogram from './Spectrogram.svelte';
	import type { BirdEvent } from '$lib/api';

	let {
		item,
		title,
		line,
		href,
		heard,
		told,
		actions,
		detail,
		open = false
	}: {
		item: BirdEvent;
		/** What the row is called in place of the bird (with no photo): for a list that is all one bird's. */
		title?: string;
		/** The line under that: when it was heard, and why it is in this list. May be empty. */
		line: string;
		/** Where the bird's name leads, if anywhere. */
		href?: string;
		/** When it was heard, for the player and for "Play …": "Today · 6:12 AM". */
		heard: string;
		/** What was said of it. */
		told?: Snippet;
		actions?: Snippet;
		/** What the row opens to, under its recording's picture. */
		detail?: Snippet;
		open?: boolean;
	} = $props();
</script>

<li class="item" class:open>
	<div class="row" class:told={!!told} class:bare={!!title}>
		{#if !title}<span class="art"><BirdArt sci={item.sci_name} size={48} radius={12} /></span>{/if}
		<span class="text">
			{#if title}
				{#if href}<a class="name when" {href}>{title}</a>{:else}<span class="name when">{title}</span>{/if}
			{:else if href}<a class="bird-name name" {href}>{item.common_name}</a>{:else}<span class="bird-name name">{item.common_name}</span>{/if}
			{#if line}<span class="line">{line}</span>{/if}
		</span>
		<span class="play">
			<PlayButton
				clip={item.clip ? { src: item.clip.url, title: item.common_name, sub: heard, sci: item.sci_name, detection: item.id } : null}
				label="{item.common_name}, {heard}"
			/>
		</span>
		<span class="more">
			<span class="sure"><Meter conf={item.max_conf} word={item.confidence_word} size="sm" /></span>
			{#if told}<span class="what">{@render told()}</span>{/if}
			{#if actions}<span class="acts">{@render actions()}</span>{/if}
		</span>
	</div>
	{#if open && detail}
		<div class="detail">
			<div class="tape">
				<Spectrogram src={item.clip?.url ?? null} height={132} axis menu info={item.clip} detection={item.id} label="Recording of the {item.common_name}" />
			</div>
			{@render detail()}
		</div>
	{/if}
</li>

<style>
	.item {
		border-top: 1px solid var(--line);
	}
	.item:first-child {
		border-top: 0;
	}
	/* Every row the same columns, so what stands under what lines up down the list. */
	.row {
		display: grid;
		grid-template-columns: 48px minmax(0, 1fr) 124px 36px auto;
		align-items: center;
		column-gap: 16px;
		min-height: 72px;
		padding: 12px 0;
	}
	.row.told {
		grid-template-columns: 48px minmax(0, 1fr) 124px 178px 36px auto;
	}
	/* (Under a bird's own row: no photo, and a lower row.) */
	.row.bare {
		grid-template-columns: minmax(0, 1fr) 124px 36px auto;
		min-height: 56px;
		padding: 8px 0;
	}
	.row.bare.told {
		grid-template-columns: minmax(0, 1fr) 124px 178px 36px auto;
	}
	/* (How sure, and what was said, stand in the columns before the play button, counted from the row's end.) */
	.sure {
		grid-column: -4;
	}
	.row.told .sure {
		grid-column: -5;
	}
	.what {
		grid-column: -4;
	}
	.name.when {
		font-size: 15px;
		font-weight: 600;
	}
	.art {
		display: grid;
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		width: fit-content;
		max-width: 100%;
		font-size: 17px;
		line-height: 1.25;
		color: var(--ink);
	}
	a.name:hover {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.line {
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-2);
		overflow-wrap: anywhere;
	}
	/* (The cells of .more take their places in the row's own columns.) */
	.more {
		display: contents;
	}
	.sure {
		grid-row: 1;
	}
	.what {
		grid-row: 1;
		min-width: 0;
	}
	.play {
		grid-column: -3;
		grid-row: 1;
		display: grid;
		width: 36px;
	}
	.acts {
		grid-column: -2;
		grid-row: 1;
		display: flex;
		justify-content: flex-end;
		gap: 6px;
	}
	/* (No wider than is comfortable to read across, however wide the list.) */
	.detail {
		display: flex;
		flex-direction: column;
		gap: 16px;
		max-width: 920px;
		padding: 4px 0 20px;
	}
	/* The recording, on a panel that is dark in both themes, as it is where Review asks about one:
	   everything that stands on it is drawn for a dark ground. */
	.tape {
		color-scheme: dark;
		--paper: var(--deep);
		--surface: var(--deep-2);
		--sunken: var(--deep);
		--line: var(--deep-line);
		--line-2: var(--deep-line);
		--ink: var(--on-deep);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
		--moss: var(--on-deep);
		--moss-ink: var(--on-deep);
		--moss-soft: var(--deep-line);
		--ember: var(--gold);
		--spec-bg: var(--deep-2);
		--spec-ink: var(--gold);
		padding: 12px;
		border-radius: 18px;
		background: var(--deep);
		color: var(--on-deep);
	}
	/* Narrower: the bird and its play button on the first line; the rest under the name. */
	@media (max-width: 860px) {
		.row,
		.row.told {
			grid-template-columns: 48px minmax(0, 1fr) auto;
			row-gap: 10px;
			column-gap: 12px;
		}
		.row.bare,
		.row.bare.told {
			grid-template-columns: minmax(0, 1fr) auto;
		}
		.play {
			grid-column: -2;
			width: auto;
		}
		.row.bare .more {
			grid-column: 1 / -1;
		}
		.more {
			grid-column: 2 / -1;
			grid-row: 2;
			display: flex;
			align-items: center;
			flex-wrap: wrap;
			gap: 8px 16px;
		}
		.acts {
			margin-left: auto;
		}
	}
</style>
