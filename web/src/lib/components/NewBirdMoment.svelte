<script lang="ts">
	/**
	 * The new-bird moment. When the station hears a bird it has never heard before, the next person
	 * to open the app is told once, by a card that rises in a corner of the window: its photo, its
	 * name, when it was first heard, its recording if one was kept, and the way to its page.
	 *
	 * It is never in the way: it is not a dialog, takes no focus, waits while a dialog is open, a
	 * page is asking for something at its foot (unsaved settings, marked data-asking) or the person
	 * is in Review, where the corner it rises in holds the answers, and
	 * is put away with its button or Esc. Only a first is marked like this (a bird back after months
	 * is news for the bell, not a moment), and each is shown once on a device; the same news stays
	 * under the bell and on the Today page for as long as the day lasts. On Today itself the
	 * headline is this news, with the bird's recording under it: the card would say it twice, so
	 * whoever opens the app there has been told, and the card doesn't rise for that bird again.
	 *
	 * It reads the day's findings (lib/news.svelte.ts), so it has nothing of its own to load but the
	 * new bird's detection, for its recording.
	 */
	import { onMount } from 'svelte';
	import { page } from '$app/state';
	import { api, type BirdEvent, type Story } from '$lib/api';
	import { isoDay, number, shortDate, time } from '$lib/format';
	import { news } from '$lib/news.svelte';
	import { station } from '$lib/station.svelte';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';
	import PlayButton from './PlayButton.svelte';

	/** When the newest new bird this device has been shown was first heard. */
	const SHOWN_KEY = 'wrennie.newbird.shown';

	let shownUpTo = $state(0);
	try {
		shownUpTo = Number(localStorage.getItem(SHOWN_KEY)) || 0;
	} catch {
		/* no storage here: the card comes back with the next page load */
	}

	// The card as it stands: the bird, its detection (for the recording), and how many others are new too.
	let found = $state<{ story: Story; event: BirdEvent | null; more: number } | null>(null);
	let looking = false;
	let dialogOpen = $state(false);

	const unshown = $derived(news.items.filter((s) => s.kind === 'first_ever' && s.common_name && s.utc_ms > shownUpTo));

	function remember(upTo: number) {
		shownUpTo = upTo;
		try {
			localStorage.setItem(SHOWN_KEY, String(upTo));
		} catch {
			/* remembered until the page is reloaded */
		}
	}

	// On Today the page's own headline tells it: the device counts as told, and no card rises.
	const onToday = $derived(page.url.pathname === '/');
	$effect(() => {
		if (!onToday || !unshown.length) return;
		remember(Math.max(...unshown.map((s) => s.utc_ms)));
		found = null;
	});

	// A first this device hasn't shown: its detection is fetched before the card rises, so the card
	// arrives whole. On a day with several (a new station's first), the latest stands for them all.
	$effect(() => {
		if (found || looking || !unshown.length || onToday) return;
		const latest = unshown.reduce((a, b) => (b.utc_ms > a.utc_ms ? b : a));
		const more = unshown.length - 1;
		looking = true;
		(latest.event_id != null ? api.event(latest.event_id).catch(() => null) : Promise.resolve(null)).then((event) => {
			looking = false;
			if (latest.utc_ms > shownUpTo) found = { story: latest, event, more }; // (not told meanwhile, on Today)
		});
	});

	// Review is answered in the corner the card would rise in: there it waits for the next page.
	const answering = $derived(page.url.pathname.startsWith('/review'));
	const showing = $derived(!!found && !dialogOpen && !answering && !onToday);

	// It counts as shown once it has really been on the screen.
	$effect(() => {
		if (!showing || !found || found.story.utc_ms <= shownUpTo) return;
		remember(found.story.utc_ms);
	});

	function close() {
		found = null;
	}

	onMount(() => {
		// Whether a dialog is open (each says so with its "open" attribute), or the page has a bar
		// at its foot asking for an answer, which the card would sit on. Such a bar may be marked as
		// it is put on the page or afterwards, so both are watched; looked at once a frame at most.
		let due = 0;
		const look = () => {
			due = 0;
			dialogOpen = !!document.querySelector('dialog[open], [data-asking]');
		};
		look();
		const watcher = new MutationObserver(() => (due ||= requestAnimationFrame(look)));
		watcher.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['open', 'data-asking'] });
		const onKey = (e: KeyboardEvent) => {
			if (e.key === 'Escape' && showing) close();
		};
		document.addEventListener('keydown', onKey);
		return () => {
			cancelAnimationFrame(due);
			watcher.disconnect();
			document.removeEventListener('keydown', onKey);
		};
	});

	const name = $derived(found?.story.common_name ?? '');
	const when = $derived.by(() => {
		if (!found) return '';
		const at = time(found.story.utc_ms, station.tz);
		const day = isoDay(found.story.utc_ms, station.tz);
		return !station.info || day === station.info.local_date ? `today at ${at}` : `${shortDate(day)} at ${at}`;
	});
	const clip = $derived(
		found?.event?.clip
			? { src: found.event.clip.url, title: name, sub: `First heard ${when}`, sci: found.story.sci_name, detection: found.event.id }
			: null
	);
	// The bird's own page; the detection's, if the station didn't say which bird it is.
	const meet = $derived(found?.event ? `/birds/${found.event.species_id}` : found?.story.event_id != null ? `/detections/${found.story.event_id}` : '/birds');
</script>

<div class="moment-place" aria-live="polite">
	{#if showing && found}
		<section class="moment card" aria-label="A new bird">
			<span class="art" aria-hidden="true"><BirdArt sci={found.story.sci_name ?? ''} w={112} h={132} radius={14} fluid /></span>
			<div class="words">
				<span class="chip chip-new">New for {station.info?.name ?? 'this station'}</span>
				<p class="name bird-name">{name}</p>
				<p class="when">First heard {when}</p>
				{#if found.more}
					<p class="when">{found.more === 1 ? 'One more bird is new today. Find it' : `${number(found.more)} more birds are new today. Find them`} under the bell.</p>
				{/if}
				<div class="acts">
					<PlayButton {clip} size={44} label="{name}, first heard {when}" />
					<a class="btn btn-ink" href={meet} onclick={close}>Meet it<Icon name="arrowRight" size={16} /></a>
				</div>
			</div>
			<button class="close" type="button" onclick={close} aria-label="Close"><Icon name="x" size={18} /></button>
		</section>
	{/if}
</div>

<style>
	/* The corner of the window, above the player when that is showing. */
	.moment {
		position: fixed;
		right: 24px;
		bottom: max(24px, calc(var(--player-room) + 4px));
		z-index: 35;
		display: flex;
		align-items: center;
		gap: 16px;
		width: min(440px, calc(100vw - 48px));
		padding: 12px;
		border-color: var(--line-2); /* it floats over the page: a firmer edge than a card in it */
		box-shadow: var(--shadow-lg);
		animation: moment-rise 0.22s cubic-bezier(0.2, 0.7, 0.2, 1);
	}
	@keyframes moment-rise {
		from {
			opacity: 0;
			transform: translateY(18px);
		}
		to {
			opacity: 1;
			transform: none;
		}
	}
	.art {
		display: block;
		flex: none;
		align-self: center;
		width: 112px;
	}
	.words {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		min-width: 0;
		flex: 1;
		padding: 2px 4px 2px 0;
	}
	/* The station's own name, however long: one line, and room left for the close button. */
	.chip {
		display: block;
		max-width: calc(100% - 36px);
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.name {
		margin-top: 8px;
		font-size: 25px;
		line-height: 1.12;
		overflow-wrap: anywhere;
	}
	.when {
		margin-top: 3px;
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.acts {
		display: flex;
		align-items: center;
		gap: 10px;
		margin-top: 12px;
	}
	.close {
		position: absolute;
		top: 6px;
		right: 6px;
		display: grid;
		place-items: center;
		width: 36px;
		height: 36px;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: transparent;
		color: var(--ink-3);
	}
	.close:hover {
		background: var(--sunken);
		color: var(--ink);
	}

	/* A phone or a small tablet: a strip across the window, above the tabs (and the player's strip). */
	@media (max-width: 1023px) {
		.moment {
			left: 10px;
			right: 10px;
			bottom: calc(84px + var(--player-room) + env(safe-area-inset-bottom));
			width: auto;
			align-items: flex-start;
			gap: 12px;
			padding: 10px;
			border-radius: 18px;
		}
		.art {
			align-self: flex-start;
			width: 76px;
		}
		.chip {
			max-width: calc(100% - 40px);
		}
		.name {
			margin-top: 6px;
			font-size: 21px;
		}
		.acts {
			margin-top: 10px;
		}
		.close {
			top: 2px;
			right: 2px;
			width: 44px;
			height: 44px;
		}
	}
</style>
