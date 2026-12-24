<script lang="ts">
	/**
	 * A bird's picture: its photo, framed by the app's one rule (only plain background is trimmed
	 * to fit; see photoFocus). Where there is no photo (none was found, photos are off, or it
	 * wouldn't load) a plain tile with Wrennie's mark holds its place, the same for every bird; and
	 * the tile shimmers while a photo is still on its way.
	 */
	import { frame, knownSubject, SMALL, studySubject } from '$lib/photoFocus';
	import { photos } from '$lib/photos.svelte';

	let {
		sci = '',
		size = 200,
		w,
		h,
		radius,
		label = '',
		fluid = false
	}: {
		sci?: string;
		size?: number;
		w?: number;
		h?: number;
		radius?: number;
		label?: string;
		fluid?: boolean;
	} = $props();

	const width = $derived(w ?? size);
	const height = $derived(h ?? size);
	const r = $derived(radius ?? Math.round(Math.min(width, height) * 0.14));
	// How much of its tile the mark takes: less of a large picture, where it would shout.
	const least = $derived(Math.min(width, height));
	const mark = $derived(least > 140 ? 26 : least > 60 ? 38 : 52);

	// The photo, when the bird has one: the small size for lists, the large one for bigger pictures.
	const pic = $derived(sci ? photos.get(sci) : undefined);
	const url = $derived(pic ? photos.url(pic, Math.max(width, height) > 140 ? 'large' : 'small') : null);
	// A photo that doesn't load (the station restarting, a dropped connection) is asked for again a
	// couple of times before the mark takes its place.
	let tries = $state<{ url: string | null; n: number }>({ url: null, n: 0 });
	const retry = $derived(tries.url === url ? tries.n : 0);
	const src = $derived(url && retry ? `${url}&try=${retry}` : url);
	let broken = $state<string | null>(null);
	const showing = $derived(!!url && broken !== url);

	function failed() {
		const failedUrl = url;
		if (retry >= 2) broken = failedUrl;
		else setTimeout(() => {
			if (url === failedUrl) tries = { url: failedUrl, n: retry + 1 };
		}, 1500 * (retry + 1));
	}

	// What stands out in the photo, so only plain background is trimmed (see photoFocus): worked out
	// once per photo, then the photo fades in already framed, onto the plain tile that waited for it.
	const key = $derived(pic ? `${pic.id}:${pic.v}` : '');
	let studied = $state(0); // bumped when this picture's photo has loaded: its bird may now be found
	const subject = $derived.by(() => {
		void studied; // read so the picture re-frames once its photo has been worked out
		return key ? knownSubject(key) : undefined;
	});
	let natural = $state(1); // the photo's own shape, once it has loaded
	const framing = $derived(subject !== undefined ? frame(subject, natural, width / height, least <= SMALL) : null);
	let loadedSrc = $state<string | null>(null);
	let imgEl = $state<HTMLImageElement | null>(null);

	function loaded(img: HTMLImageElement) {
		if (img.naturalWidth && img.naturalHeight) natural = img.naturalWidth / img.naturalHeight;
		if (key && knownSubject(key) === undefined) studySubject(key, img);
		// Look again at what was found, whoever worked it out: when a page shows the same bird
		// twice, the other picture may have done it a moment ago, and this one must not go on
		// waiting for an answer that has already come.
		studied++;
		loadedSrc = src;
	}
	// A photo already in the browser's cache can finish before its load event is listened for.
	$effect(() => {
		if (imgEl?.complete && imgEl.naturalWidth && loadedSrc !== src) loaded(imgEl);
	});

	// The photo is here, in its frame.
	const arrived = $derived(showing && loadedSrc === src && !!framing);
	// On its way: the photo itself is being loaded, or the station hasn't yet looked for this bird's.
	const coming = $derived(showing ? !arrived : !!sci && photos.coming(sci));
	// The mark is for a bird whose photo isn't here. A bird that has one is never shown the mark
	// first (its tile waits, plain), and nor is any bird before the list of photos has come.
	const marked = $derived(!showing && photos.ready);
</script>

<div
	class="plate"
	class:coming
	style:width={fluid ? '100%' : `${width}px`}
	style:height={fluid ? 'auto' : `${height}px`}
	style:aspect-ratio={fluid ? `${width} / ${height}` : undefined}
	style:border-radius="{r}px"
>
	{#if marked}
		<svg class="mark" viewBox="210 240 875 800" style:width="{mark}%" aria-hidden="true" focusable="false">
			<path
				fill-rule="evenodd"
				d="M228 818 L669 329 C714 279 766 255 821 255 C893 255 956 302 974 373 L1069 402 L974 457 L974 583 C974 709 894 818 785 818 L785 615 L590 818 Z M900 391 A33.5 33.5 0 1 0 833 391 A33.5 33.5 0 1 0 900 391 Z"
			/>
			<path d="M590 818 H785 L610 1024 H414 Z" />
		</svg>
	{/if}
	{#if showing}
		{#key src}
			{#if framing?.gaps && loadedSrc === src}
				<img class="backdrop" {src} alt="" aria-hidden="true" />
			{/if}
			<img
				bind:this={imgEl}
				{src}
				alt=""
				loading="lazy"
				decoding="async"
				class="photo"
				class:framed={!!framing}
				class:ready={loadedSrc === src && !!framing}
				class:fade-x={framing?.gaps === 'x'}
				class:fade-y={framing?.gaps === 'y'}
				style:left={framing?.left}
				style:top={framing?.top}
				style:width={framing?.width}
				style:height={framing?.height}
				onload={(e) => loaded(e.currentTarget as HTMLImageElement)}
				onerror={failed}
			/>
		{/key}
	{/if}
	{#if label}<span class="label" class:on-photo={showing}>{label}</span>{/if}
</div>

<style>
	.plate {
		position: relative;
		flex-shrink: 0;
		overflow: hidden;
		/* The tile a photo sits on, and waits on: quiet beside the photos around it, in both themes. */
		background: color-mix(in oklab, var(--sage) 17%, var(--surface));
	}
	.mark {
		position: absolute;
		inset: 0;
		margin: auto;
		height: auto;
		display: block;
		fill: color-mix(in oklab, var(--sage) 60%, var(--surface));
	}
	/* On its way: a soft light crosses the tile, until the photo is there. */
	@media (prefers-reduced-motion: no-preference) {
		.plate.coming::after {
			content: '';
			position: absolute;
			inset: 0;
			background: linear-gradient(100deg, transparent 32%, color-mix(in oklab, var(--surface) 70%, transparent) 50%, transparent 68%);
			background-size: 260% 100%;
			animation: crossing 1.9s ease-in-out infinite;
		}
	}
	@keyframes crossing {
		from {
			background-position: 130% 0;
		}
		to {
			background-position: -30% 0;
		}
	}
	img {
		position: absolute;
		display: block;
		max-width: none;
		max-height: none;
	}
	.photo {
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
		opacity: 0;
	}
	.photo.framed {
		inset: auto;
		object-fit: fill; /* the frame keeps the photo's own shape */
	}
	.photo.ready {
		opacity: 1;
	}
	/* The photo's edges melt into the blurred copy that fills the gaps beside or above it. */
	.photo.fade-x {
		mask-image: linear-gradient(to right, transparent, #000 9%, #000 91%, transparent);
	}
	.photo.fade-y {
		mask-image: linear-gradient(to bottom, transparent, #000 9%, #000 91%, transparent);
	}
	.backdrop {
		inset: -12%;
		width: 124%;
		height: 124%;
		object-fit: cover;
		filter: blur(22px) saturate(1.15) brightness(0.92);
	}
	@media (prefers-reduced-motion: no-preference) {
		.photo {
			transition: opacity 0.25s ease;
		}
	}
	.label {
		position: absolute;
		left: 14px;
		top: 12px;
		font-family: var(--mono);
		font-size: 10px;
		letter-spacing: 0.14em;
		color: var(--ink-3);
	}
	.label.on-photo {
		padding: 3px 7px;
		border-radius: 6px;
		background: rgb(0 0 0 / 0.45);
		color: #fff;
	}
</style>
