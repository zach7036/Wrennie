<script lang="ts">
	/**
	 * What's new: what changed in the version just installed, each change in a line, and one way
	 * on: "Got it". Someone who just set up their station gets a short welcome instead, with the main
	 * things Wrennie does. Shown once to each person (see ``whatsnew.svelte.ts``). It fits a short window
	 * whole: a long list scrolls inside, and the button stays in view. While there is more of the list
	 * below, "More below" says so and goes there (many phones and Macs show no scrollbar until something
	 * is scrolled).
	 */
	import { goto } from '$app/navigation';
	import Icon from './Icon.svelte';
	import { whatsNew } from '$lib/whatsnew.svelte';

	let dialog = $state<HTMLDialogElement | null>(null);
	let list = $state<HTMLElement | null>(null);
	let onward = $state<HTMLButtonElement | null>(null);
	let further = $state<HTMLButtonElement | null>(null);
	/** The list is longer than the pop-up shows; and there is more of it below what is in view. */
	let scrolls = $state(false);
	let more = $state(false);
	const notes = $derived(whatsNew.showing);
	const open = $derived(notes.length > 0);
	const one = $derived(notes.length === 1 ? notes[0] : null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});

	function measure() {
		if (!list) return;
		scrolls = list.scrollHeight > list.clientHeight + 1;
		const left = list.scrollHeight - list.clientHeight - list.scrollTop > 8;
		// (The button goes once the end is in view: the keyboard goes on to "Got it".)
		if (more && !left && further && document.activeElement === further) onward?.focus();
		more = left;
	}
	$effect(() => {
		if (!list) return;
		const watch = new ResizeObserver(measure);
		watch.observe(list);
		for (const part of list.children) watch.observe(part); // (its words may take more lines later)
		return () => watch.disconnect();
	});
	/** On by nearly what is in view, so that the last lines read are still there. */
	function down() {
		list?.scrollBy({ top: list.clientHeight - 130, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
	}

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
				{#if !whatsNew.first}<p class="over"><Icon name="sparkle" size={14} />{whatsNew.again ? 'Release notes' : 'Wrennie was updated'}</p>{/if}
				<h2 id="whatsnew-title">{whatsNew.first ? 'Welcome to Wrennie' : one ? `What’s new in Wrennie ${one.version}` : whatsNew.again ? 'What’s new in each version' : 'What’s new since you last looked'}</h2>
				{#if one}<p class="lead">{one.headline}{#if day(one.date)}{' '}<span class="date">· {day(one.date)}</span>{/if}</p>{/if}
			</header>
			<div class="holds">
			<!-- svelte-ignore a11y_no_noninteractive_tabindex (a list that scrolls has to be reachable by keyboard) -->
			<div class="notes" class:more bind:this={list} onscroll={measure} role="group" aria-labelledby="whatsnew-title" tabindex={scrolls ? 0 : undefined}>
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
			{#if more}
				<div class="fade"><button class="further" type="button" bind:this={further} onclick={down}>More below<Icon name="arrowDown" size={15} weight={2.4} /></button></div>
			{/if}
			</div>
			<footer>
				{#if !whatsNew.again}<p class="hint">{whatsNew.first ? 'What’s new in each version is on the Station page, under Updates.' : 'You can find this again on the Station page, under Updates.'}</p>{/if}
				<!-- (The way on is where the keyboard starts: Enter is "Got it".) -->
				<!-- svelte-ignore a11y_autofocus -->
				<button class="btn btn-ink" type="button" autofocus bind:this={onward} onclick={() => whatsNew.close()}>{whatsNew.again ? 'Close' : 'Got it'}</button>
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
	.holds {
		position: relative;
		display: flex;
		flex-direction: column;
		min-height: 0;
	}
	.notes {
		min-height: 0;
		overflow-y: auto;
		scrollbar-width: thin;
		scrollbar-color: var(--ink-3) transparent;
		padding: 0 26px 6px;
		border-top: 1px solid var(--line);
	}
	.notes.more {
		scroll-padding-bottom: 96px; /* (a link reached by keyboard comes to rest above the button) */
	}
	.notes:focus-visible {
		outline-offset: -3px;
	}
	/* There is more: the last lines in view fade out behind the button that goes there. */
	.fade {
		position: absolute;
		inset: auto 14px 0 0;
		height: 100px;
		display: flex;
		align-items: flex-end;
		justify-content: center;
		padding: 0 0 10px 14px;
		pointer-events: none;
		background: linear-gradient(to bottom, transparent, var(--surface) 50%);
	}
	.further {
		pointer-events: auto;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		min-height: 36px;
		padding: 0 16px;
		border: 1px solid var(--moss);
		border-radius: 999px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font: inherit;
		font-size: 14px;
		font-weight: 650;
		cursor: pointer;
		box-shadow: var(--shadow);
	}
	.further:hover {
		border-color: var(--moss-ink);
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
