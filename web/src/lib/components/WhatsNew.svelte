<script lang="ts">
	/**
	 * What's new: what changed in the version just installed, each change in a line, and one way
	 * on: "Got it". Shown once to each person (see ``whatsnew.svelte.ts``). It fits a short window
	 * whole: a long list scrolls inside, and the button stays in view.
	 */
	import { goto } from '$app/navigation';
	import Icon from './Icon.svelte';
	import { whatsNew } from '$lib/whatsnew.svelte';

	let dialog = $state<HTMLDialogElement | null>(null);
	const notes = $derived(whatsNew.showing);
	const open = $derived(notes.length > 0);
	const one = $derived(notes.length === 1 ? notes[0] : null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});

	/** A day as it is said in a sentence, where the notes give one. */
	const day = (iso: string) => {
		const [y, m, d] = iso.split('-').map(Number);
		if (!y || !m || !d) return '';
		return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', year: 'numeric', month: 'long', day: 'numeric' });
	};

	async function show(e: MouseEvent, href: string) {
		e.preventDefault();
		await whatsNew.close();
		await goto(href);
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="whatsnew-title" onclose={() => whatsNew.close()} onclick={(e) => e.target === dialog && whatsNew.close()}>
	{#if open}
		<div class="box">
			<header>
				<p class="over"><Icon name="sparkle" size={14} />{whatsNew.again ? 'Release notes' : 'Wrennie was updated'}</p>
				<h2 id="whatsnew-title">{one ? `What’s new in Wrennie ${one.version}` : whatsNew.again ? 'What’s new in each version' : 'What’s new since you last looked'}</h2>
				{#if one}<p class="lead">{one.headline}{#if day(one.date)}{' '}<span class="date">· {day(one.date)}</span>{/if}</p>{/if}
			</header>
			<div class="notes">
				{#each notes as note (note.version)}
					{#if !one}
						<h3>Wrennie {note.version}{#if day(note.date)}{' '}<span class="date">· {day(note.date)}</span>{/if}</h3>
						<p class="lead in">{note.headline}</p>
					{/if}
					<ul>
						{#each note.changes as change (change.title)}
							<li>
								<span class="dot" aria-hidden="true"></span>
								<span class="change">
									<strong>{change.title}</strong>
									<span>
										{change.text}
										{#if change.href}<a class="where" href={change.href} onclick={(e) => show(e, change.href!)}>{change.link ?? 'Show me'}<Icon name="arrowRight" size={13} /></a>{/if}
									</span>
								</span>
							</li>
						{/each}
					</ul>
				{/each}
			</div>
			<footer>
				{#if !whatsNew.again}<p class="hint">You can find this again on the Station page, under Updates.</p>{/if}
				<!-- (The way on is where the keyboard starts: Enter is "Got it".) -->
				<!-- svelte-ignore a11y_autofocus -->
				<button class="btn btn-ink" type="button" autofocus onclick={() => whatsNew.close()}>{whatsNew.again ? 'Close' : 'Got it'}</button>
			</footer>
		</div>
	{/if}
</dialog>

<style>
	dialog {
		width: min(560px, calc(100vw - 24px));
		max-height: calc(100dvh - 32px);
		margin: auto;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
		overflow: hidden;
	}
	dialog[open] {
		display: flex;
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
	}
	.box {
		display: flex;
		flex-direction: column;
		min-height: 0;
		width: 100%;
	}
	header {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 24px 26px 14px;
	}
	.over {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 13px;
		font-weight: 650;
		color: var(--moss-ink);
	}
	h2 {
		font-size: 22px;
		line-height: 1.2;
		letter-spacing: -0.02em;
	}
	.lead {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.lead.in {
		margin: 2px 0 10px;
	}
	.date {
		color: var(--ink-3);
	}
	/* The changes: they scroll here if there are more than the window holds. */
	.notes {
		min-height: 0;
		overflow-y: auto;
		padding: 0 26px 6px;
		border-top: 1px solid var(--line);
	}
	h3 {
		margin-top: 16px;
		font-size: 15.5px;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: grid;
		grid-template-columns: 8px minmax(0, 1fr);
		gap: 12px;
		padding: 12px 0;
		border-top: 1px solid var(--line);
	}
	li:first-child {
		border-top: 0;
	}
	.dot {
		width: 8px;
		height: 8px;
		margin-top: 7px;
		border-radius: 50%;
		background: var(--moss);
	}
	.change {
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.change strong {
		font-size: 15px;
		color: var(--ink);
	}
	/* Where a change is, at the end of its line. */
	.where {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		font-weight: 600;
		white-space: nowrap;
		color: var(--moss-ink);
	}
	footer {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px 16px;
		flex-wrap: wrap;
		padding: 14px 26px 20px;
		border-top: 1px solid var(--line);
	}
	footer .btn {
		margin-left: auto;
	}
	.hint {
		font-size: 13px;
		color: var(--ink-3);
	}
	@media (max-width: 480px) {
		header {
			padding: 20px 20px 12px;
		}
		.notes {
			padding: 0 20px 4px;
		}
		footer {
			padding: 12px 20px 16px;
		}
	}
</style>
