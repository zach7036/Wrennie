<script lang="ts">
	/**
	 * The two halves that greet people before they are in the app. On one, Wrennie's name and the
	 * thing to do (sign in, make a new station yours, wait for a share link to open); on the other,
	 * the owner's photograph of a wren, mid-song. On a phone the photograph is a short band above
	 * the words.
	 */
	import type { Snippet } from 'svelte';
	import Icon from './Icon.svelte';
	import Wordmark from './Wordmark.svelte';

	let {
		title,
		lede = '',
		overline = '',
		wide = false,
		promise = true,
		children
	}: {
		/** The sentence the page opens with. */
		title: string;
		lede?: string;
		/** A word or two above the title. */
		overline?: string;
		/** Room for a form with fields side by side. */
		wide?: boolean;
		/** The line at the foot about where recordings are kept: said to whoever runs the station. */
		promise?: boolean;
		children: Snippet;
	} = $props();
</script>

<div class="auth">
	<main class="side">
		<div class="brand"><Wordmark height={44} label="Wrennie" /></div>
		<section class="sheet" class:wide aria-labelledby="auth-title">
			<div class="opening">
				{#if overline}<p class="overline">{overline}</p>{/if}
				<h1 id="auth-title">{title}</h1>
				{#if lede}<p class="lede">{lede}</p>{/if}
			</div>
			{@render children()}
		</section>
		{#if promise}
			<p class="promise">
				<Icon name="shield" size={17} />
				<span>Your recordings stay on your station. They’re never sent anywhere unless you set that up.</span>
			</p>
		{/if}
	</main>
	<figure class="photo">
		<img src="/img/wren.jpg" alt="A small brown wren on a mossy branch among green leaves, its beak wide open in song." />
		<figcaption>
			<span class="rule" aria-hidden="true"></span>
			<span class="tagline">Bringing nature closer</span>
			<span class="caption">A wren, mid-song.</span>
		</figcaption>
	</figure>
</div>

<style>
	.auth {
		display: grid;
		grid-template-columns: minmax(0, 0.92fr) minmax(0, 1fr);
		min-height: 100dvh;
		background: var(--surface);
	}
	.side {
		display: flex;
		flex-direction: column;
		min-width: 0;
		padding: 44px clamp(28px, 4.7vw, 72px) 32px;
	}
	.brand {
		display: flex;
	}
	/* The words sit in the middle of what is left between the name and the foot. */
	.sheet {
		display: flex;
		flex-direction: column;
		gap: 18px;
		width: 100%;
		max-width: 420px;
		margin: auto 0;
		padding: 28px 0;
	}
	.sheet.wide {
		max-width: 540px;
	}
	.opening {
		display: flex;
		flex-direction: column;
		gap: 10px;
		margin-bottom: 6px;
	}
	h1 {
		font-family: var(--serif);
		font-optical-sizing: auto;
		font-weight: 400;
		font-size: clamp(36px, 3.2vw, 50px);
		line-height: 1.05;
		letter-spacing: -0.02em;
		overflow-wrap: anywhere;
	}
	.promise {
		display: flex;
		align-items: flex-start;
		gap: 8px;
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-3);
	}

	/* The photograph: as tall as the window, and staying put if the words beside it run longer. */
	.photo {
		position: sticky;
		top: 0;
		height: 100dvh;
		margin: 0;
		overflow: hidden;
		background: var(--forest);
	}
	.photo img {
		display: block;
		width: 100%;
		height: 100%;
		object-fit: cover;
		object-position: 50% 42%;
	}
	/* A shade under the words, so they read over leaves of any brightness. */
	.photo::after {
		content: '';
		position: absolute;
		inset: 0;
		background: linear-gradient(180deg, transparent 45%, color-mix(in oklab, var(--deep) 80%, transparent));
		pointer-events: none;
	}
	figcaption {
		position: absolute;
		left: clamp(28px, 3.7vw, 56px);
		right: 28px;
		bottom: clamp(28px, 7vh, 56px);
		z-index: 1;
		color: var(--on-deep);
	}
	.rule {
		display: block;
		width: 56px;
		height: 4px;
		margin-bottom: 18px;
		border-radius: 2px;
		background: var(--gold);
	}
	/* Written as the logo writes it: small letters, set wide apart. */
	.tagline {
		display: block;
		font-size: clamp(22px, 2vw, 29px);
		font-weight: 400;
		line-height: 1.2;
		letter-spacing: 0.15em;
	}
	.caption {
		display: block;
		margin-top: 10px;
		font-family: var(--serif);
		font-style: italic;
		font-size: 18px;
		color: color-mix(in oklab, var(--on-deep) 86%, transparent);
	}

	/* A short window: the same page, a little closer together, so a form still fits whole. */
	@media (max-height: 760px) {
		.side {
			padding-top: 32px;
			padding-bottom: 24px;
		}
		.sheet {
			gap: 16px;
			padding: 20px 0;
		}
		h1 {
			font-size: clamp(34px, 2.9vw, 44px);
		}
	}

	/* A phone or a narrow window: the photograph is a band along the top. */
	@media (max-width: 860px) {
		.auth {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: auto 1fr;
		}
		.photo {
			position: relative;
			order: -1;
			height: clamp(132px, 22dvh, 220px);
		}
		.photo img {
			object-position: 50% 27%;
		}
		.photo::after {
			background: linear-gradient(180deg, transparent 30%, color-mix(in oklab, var(--deep) 72%, transparent));
		}
		figcaption {
			left: 20px;
			right: 20px;
			bottom: 14px;
		}
		.rule {
			width: 36px;
			height: 3px;
			margin-bottom: 8px;
		}
		.tagline {
			font-size: 15px;
			letter-spacing: 0.13em;
		}
		/* Still read out; the band has room for one line. */
		.caption {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
		.side {
			padding: 24px 20px 24px;
		}
		.sheet,
		.sheet.wide {
			max-width: 520px;
			margin: 0;
			padding: 28px 0 32px;
		}
		h1 {
			font-size: 34px;
		}
	}
</style>
