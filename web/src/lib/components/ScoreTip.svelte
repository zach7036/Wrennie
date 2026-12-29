<script lang="ts">
	/**
	 * A pop-up for admins: when the same few birds are often false detections, give just those a
	 * higher score. It names the birds someone here has said no to a few times, if there are any
	 * (see ``scoretip.svelte.ts``), and never rises over a page where recordings are being answered.
	 */
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import { fixed, plural } from '$lib/format';
	import { scoreTip } from '$lib/scoretip.svelte';

	let dialog = $state<HTMLDialogElement | null>(null);
	const tip = $derived(scoreTip.due);
	const answering = $derived(/^\/(review|detections|station\/sound-check)(\/|$)/.test(page.url.pathname));
	const open = $derived(!!tip && (scoreTip.again || !answering));
	const one = $derived(tip?.birds.length === 1 ? tip.birds[0] : null);

	$effect(() => {
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		else if (!open && dialog.open) dialog.close();
	});

	// What was just answered may have made a bird one that is often wrong.
	let was = false;
	$effect(() => {
		if (was && !answering) void scoreTip.look(true);
		was = answering;
	});

	async function show(e: MouseEvent, href: string) {
		e.preventDefault();
		await scoreTip.close();
		await goto(href);
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_noninteractive_element_interactions -->
<dialog bind:this={dialog} aria-labelledby="scoretip-title" onclose={() => open && scoreTip.close()} onclick={(e) => e.target === dialog && scoreTip.close()}>
	{#if tip && open}
		<div class="box">
			<header>
				<p class="over"><Icon name="sparkle" size={14} />Tip</p>
				<h2 id="scoretip-title">{one ? `Getting false detections of the ${one.common_name}?` : 'Getting false detections of the same few birds?'}</h2>
				<p class="lead">
					BirdNET sometimes mistakes a noise for a bird, and it’s often the same few birds. Most of those mistakes score low, so give just those
					birds a higher score.
				</p>
			</header>
			<div class="mid">
				<ul>
					{#each tip.birds as b (b.species_id)}
						<li>
							<a href="/birds/{b.species_id}#rules" onclick={(e) => show(e, `/birds/${b.species_id}#rules`)}>
								<BirdArt sci={b.sci_name} size={44} radius={11} />
								<span class="who"><strong>{b.common_name}</strong><span>You said no {plural(b.wrong, 'time')}</span></span>
								<span class="to"><b class="mono">{fixed(tip.raise_to, 2)}</b><Icon name="arrowRight" size={15} /></span>
							</a>
						</li>
					{:else}
						<li class="row">
							<span class="who"><strong>A bird that’s often wrong</strong><span>Change it on that bird’s page</span></span>
							<span class="to"><b class="mono">{fixed(tip.raise_to, 2)}</b></span>
						</li>
					{/each}
					<li class="row rest">
						<span class="who"><strong>Every other bird</strong><span>Stays as it is, so quiet ones still count</span></span>
						<span class="to"><b class="mono">{fixed(tip.score, 2)}</b></span>
					</li>
				</ul>
				<div class="how">
					<p>
						On the bird’s page, under <strong>At your station</strong>, set <strong>Counts from a score of</strong> to {fixed(tip.raise_to, 2)}, or
						{fixed(tip.firmer, 2)} if it keeps happening.
					</p>
					<p class="hint">A real one that scores lower won’t be recorded either. Earlier low scores can be left out there too.</p>
				</div>
			</div>
			<footer>
				{#if !scoreTip.again}<p class="hint">To read this again: Settings → Detection.</p>{/if}
				<span class="ways">
					{#if !tip.birds.length}<a class="btn btn-line" href="/birds" onclick={(e) => show(e, '/birds')}>Choose a bird</a>{/if}
					<!-- svelte-ignore a11y_autofocus -->
					<button class="btn btn-ink" type="button" autofocus onclick={() => scoreTip.close()}>{scoreTip.again ? 'Close' : 'Got it'}</button>
				</span>
			</footer>
		</div>
	{/if}
</dialog>

<style>
	dialog {
		width: min(544px, calc(100vw - 24px));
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
	.box {
		display: flex;
		flex-direction: column;
		min-height: 0;
		width: 100%;
	}
	/* (What doesn't fit a short window scrolls here: the way on stays in view.) */
	.mid {
		min-height: 0;
		overflow-y: auto;
	}
	dialog::backdrop {
		background: color-mix(in oklab, var(--deep) 46%, transparent);
	}
	header {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 24px 26px 16px;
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
		text-wrap: balance;
	}
	.lead {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	/* The birds, and every other one: what each counts from, side by side. */
	ul {
		display: flex;
		flex-direction: column;
		gap: 8px;
		list-style: none;
		margin: 0;
		padding: 0 26px;
	}
	li a,
	.row {
		display: flex;
		align-items: center;
		gap: 12px;
		min-height: 64px;
		padding: 9px 14px;
		border: 1px solid var(--moss);
		border-radius: 14px;
		background: var(--moss-soft);
		color: var(--ink);
	}
	li a:hover {
		border-color: var(--ink);
	}
	.row.rest {
		border-color: var(--line);
		background: none;
	}
	.who {
		display: flex;
		flex: 1;
		flex-direction: column;
		min-width: 0;
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.who strong {
		font-size: 15px;
		font-weight: 650;
		color: var(--ink);
	}
	.to {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		font-size: 18px;
	}
	.rest .to {
		color: var(--ink-2);
	}
	.how {
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 16px 26px 18px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.how strong {
		font-weight: 600;
		color: var(--ink);
	}
	footer {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 12px 16px;
		padding: 14px 26px 20px;
		border-top: 1px solid var(--line);
	}
	.ways {
		display: flex;
		gap: 10px;
		margin-left: auto;
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	@media (max-width: 480px) {
		footer .hint {
			display: none;
		}
		li a,
		.row {
			min-height: 58px;
			padding-block: 6px;
		}
		/* (A long name takes two lines here. With three of those the pop-up still shows whole.) */
		.who strong {
			line-height: 1.25;
		}
		header {
			gap: 4px;
			padding: 16px 20px 10px;
		}
		ul {
			gap: 6px;
			padding: 0 20px;
		}
		.how {
			gap: 4px;
			padding: 10px 20px 12px;
		}
		footer {
			padding: 10px 20px 14px;
		}
	}
</style>
