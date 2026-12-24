<script lang="ts">
	/**
	 * Wrennie's mark: the wren, drawn from a few straight cuts and one curve. It takes the colour of
	 * the words around it (forest on cream, cream on the dark theme and on a forest tile), so it is
	 * set by whoever places it. The installed app's icon is the cream bird on a forest tile
	 * (static/icons); the browser tab's is the bird alone (static/favicon.svg).
	 */
	let { height = 34 }: { height?: number } = $props();
	const width = $derived(Math.round((height * 875) / 800));
</script>

<svg class="logo" viewBox="210 240 875 800" {width} {height} aria-hidden="true" focusable="false">
	<path
		fill="currentColor"
		fill-rule="evenodd"
		d="M228 818 L669 329 C714 279 766 255 821 255 C893 255 956 302 974 373 L1069 402 L974 457 L974 583 C974 709 894 818 785 818 L785 615 L590 818 Z M900 391 A33.5 33.5 0 1 0 833 391 A33.5 33.5 0 1 0 900 391 Z"
	/>
	<path fill="currentColor" d="M590 818 H785 L610 1024 H414 Z" />
</svg>

<style>
	.logo {
		display: block;
		flex: none;
	}
</style>
