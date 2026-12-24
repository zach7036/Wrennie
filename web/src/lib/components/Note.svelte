<script lang="ts">
	/**
	 * A station's note, drawn from its text: paragraphs, lists, bold, italic and links. Nothing in
	 * it is treated as HTML (lib/note.ts), and a link opens in a tab of its own.
	 */
	import { parseNote, type Inline } from '$lib/note';

	let { text }: { text: string } = $props();
	const blocks = $derived(parseNote(text));
</script>

{#snippet inline(parts: Inline[])}
	{#each parts as part, k (k)}{#if part.t === 'link'}<a href={part.href} target="_blank" rel="noopener noreferrer">{part.v}</a>{:else if part.t === 'b'}<strong>{part.v}</strong>{:else if part.t === 'i'}<em>{part.v}</em>{:else}{part.v}{/if}{/each}
{/snippet}

<div class="note">
	{#each blocks as block, i (i)}
		{#if block.type === 'ul'}
			<ul>
				{#each block.items as item, j (j)}<li>{@render inline(item)}</li>{/each}
			</ul>
		{:else}
			<p>
				{#each block.lines as line, j (j)}{#if j}<br />{/if}{@render inline(line)}{/each}
			</p>
		{/if}
	{/each}
</div>

<style>
	.note {
		display: flex;
		flex-direction: column;
		gap: 8px;
		font-size: 15px;
		line-height: 1.55;
		overflow-wrap: anywhere;
	}
	ul {
		margin: 0;
		padding-left: 20px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	a {
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
</style>
