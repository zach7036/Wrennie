<script lang="ts" module>
	/** The setup wizard's steps, after the station is claimed. */
	export const STEPS = [
		{ href: '/setup/station', label: 'Name and place' },
		{ href: '/setup/choices', label: 'What’s on' },
		{ href: '/setup/listening', label: 'Listening' },
		{ href: '/setup/birdnet', label: 'BirdNET' },
		{ href: '/setup/history', label: 'History' },
		{ href: '/setup/done', label: 'Ready' }
	] as const;
</script>

<script lang="ts">
	/**
	 * One step of setting a new station up. Along the top, Wrennie's name, the six steps (the ones
	 * done can be gone back to) and the way out. Under it, the question on one side ("Step 2 of 6",
	 * its name and a few lines about it) and the answer on the other, in a card whose foot holds the
	 * way on: the main button at the bottom right, "Back" beside it. The foot stays in the window
	 * when a step runs longer than it.
	 *
	 * A station that has moved has no steps to go through, only a welcome: with ``overline`` the
	 * steps are left out, and that word stands where "Step 2 of 6" would.
	 */
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import Wordmark from './Wordmark.svelte';

	let {
		step = 0,
		overline,
		title,
		lead,
		children,
		actions
	}: { step?: number; overline?: string; title: string; lead?: string; children: Snippet; actions?: Snippet } = $props();
</script>

<div class="page">
	<header class="top">
		<a class="brand" href="/" aria-label="Wrennie home"><Wordmark height={34} /></a>
		<nav class="steps" aria-label="Setting up" hidden={!!overline}>
			<ol>
				{#each STEPS as s, i (s.href)}
					<li class:done={i < step} class:on={i === step}>
						{#if i < step}
							<a href={s.href}>
								<span class="dot" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
								<span class="step-label">{s.label}</span>
							</a>
						{:else}
							<span class="at" aria-current={i === step ? 'step' : undefined}>
								<span class="dot" aria-hidden="true">{i + 1}</span>
								<span class="step-label">{s.label}</span>
							</span>
						{/if}
					</li>
				{/each}
			</ol>
		</nav>
		<a class="later" href="/">{overline ? 'Read this later' : 'Finish later'}</a>
	</header>

	<main class="wizard">
		<div class="about">
			<p class="count">{overline ?? `Step ${step + 1} of ${STEPS.length}`}</p>
			<h1 id="wizard-title">{title}</h1>
			{#if lead}<p class="lead">{lead}</p>{/if}
		</div>
		<section class="card sheet" aria-labelledby="wizard-title">
			<div class="answer">{@render children()}</div>
			{#if actions}<div class="actions">{@render actions()}</div>{/if}
		</section>
	</main>
</div>

<style>
	.page {
		min-height: 100dvh;
	}
	.top {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr);
		align-items: center;
		gap: 12px 24px;
		min-height: 72px;
		padding: 0 clamp(16px, 2.6vw, 40px);
		border-bottom: 1px solid var(--line);
		background: var(--surface);
	}
	.brand {
		display: inline-flex;
		justify-self: start;
	}
	.later {
		grid-column-end: -1; /* (at the far end with or without the steps between) */
		justify-self: end;
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		font-size: 14px;
		font-weight: 600;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.later:hover {
		color: var(--ink);
	}

	/* The six steps: a numbered dot each, a tick once done, a hairline from one to the next. */
	.steps ol {
		display: flex;
		align-items: center;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.steps li {
		display: flex;
		align-items: center;
	}
	.steps li + li::before {
		content: '';
		width: clamp(12px, 2vw, 32px);
		height: 1px;
		margin: 0 10px;
		background: var(--line-2);
	}
	.steps li > a,
	.steps li > .at {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		min-height: 44px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.steps a:hover {
		color: var(--ink);
	}
	.dot {
		display: grid;
		place-items: center;
		flex: none;
		width: 26px;
		height: 26px;
		border: 1.5px solid var(--line-2);
		border-radius: 50%;
		font-size: 12.5px;
		font-weight: 700;
		font-variant-numeric: tabular-nums;
	}
	.done .dot {
		border-color: transparent;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.on .dot {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
	.on > .at {
		color: var(--ink);
	}

	.wizard {
		display: grid;
		grid-template-columns: minmax(0, 340px) minmax(0, 700px);
		justify-content: center;
		align-items: start;
		gap: 24px 64px;
		padding: 28px clamp(16px, 2.6vw, 40px) 32px;
	}
	/* The question keeps its place while a long answer is read down. */
	.about {
		position: sticky;
		top: 28px;
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding-top: 6px;
	}
	.count {
		font-size: 14px;
		font-weight: 650;
		color: var(--moss-ink);
	}
	h1 {
		font-size: clamp(30px, 2.6vw, 38px);
		line-height: 1.1;
		letter-spacing: -0.028em;
	}
	.lead {
		font-size: 15.5px;
		line-height: 1.55;
		color: var(--ink-2);
	}
	.sheet {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.answer {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: 28px clamp(20px, 2.4vw, 32px);
	}
	/* The way on, at the foot of the card and of the window, whichever comes first. (Its ground is
	   the card's own, so the corners it keeps for the card's foot don't show while it floats.) */
	.actions {
		position: sticky;
		bottom: 0;
		display: flex;
		justify-content: flex-end;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
		padding: 14px clamp(20px, 2.4vw, 32px);
		border-top: 1px solid var(--line);
		border-radius: 0 0 calc(var(--radius-lg) - 1px) calc(var(--radius-lg) - 1px);
		background: var(--surface);
	}

	/* Six steps and their names need the room: under this the name and the way out take only what
	   they need, and the hairlines between the steps are shorter. */
	@media (max-width: 1320px) {
		.top {
			grid-template-columns: auto minmax(0, 1fr) auto;
		}
		.steps {
			justify-self: center;
		}
		.steps li + li::before {
			width: clamp(8px, 1.4vw, 32px);
			margin: 0 6px;
		}
	}
	/* A narrower window: the question above its answer, and the steps in a row of their own (the
	   bar can't hold them beside the name). */
	@media (max-width: 1100px) {
		.wizard {
			grid-template-columns: minmax(0, 700px);
			padding-top: 28px;
		}
		.about {
			position: static;
			padding-top: 0;
		}
		.top {
			grid-template-columns: minmax(0, 1fr) auto;
			padding-top: 6px;
			padding-bottom: 10px;
		}
		.steps {
			grid-column: 1 / -1;
			grid-row: 2;
			justify-self: stretch;
		}
		.steps ol {
			justify-content: space-between;
		}
		.steps li + li {
			flex: 1;
		}
		.steps li + li::before {
			flex: 1;
			width: auto;
			min-width: 8px;
		}
	}
	@media (max-width: 780px) {
		/* Out of sight, still read out: in a narrow window a step is its dot, and "Step 2 of 6" says the rest. */
		.step-label {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
		.steps li > a,
		.steps li > .at {
			justify-content: center;
			min-width: 44px;
		}
		.steps li + li::before {
			margin: 0 2px;
		}
	}
	@media (max-width: 640px) {
		.wizard {
			padding-top: 22px;
			padding-bottom: 32px;
		}
		.answer {
			padding: 22px 18px;
		}
		.actions {
			padding: 12px 18px;
		}
	}
</style>
