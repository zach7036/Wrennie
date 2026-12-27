<script lang="ts">
	/**
	 * "Sound": everything that changes what the microphone sounds like on this device, in the one
	 * place that opens from one button on the Live panel: which microphone, how loud, and the
	 * listening aids. None of it changes what the station hears, keeps or counts.
	 */
	import { dismissable } from '$lib/dismiss';
	import { listen } from '$lib/listen.svelte';
	import { PITCHES, player } from '$lib/player.svelte';
	import Icon from './Icon.svelte';

	let open = $state(false);

	const sources = $derived(listen.info?.sources ?? []);
	// The pitch is one of this person's listening aids: the same for recordings and for the microphone.
	const pitch = $derived(player.aids.pitch);
	const percent = $derived(`${Math.round(listen.volume * 100)}%`);

	/** The menu opens whole in the window: where its foot would fall below it (the page scrolled so
	 *  that the button stands low), the page moves just enough to show it all. */
	function whole(node: HTMLElement) {
		node.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	}
</script>

<div class="sound" use:dismissable={() => (open = false)}>
	<button class="trigger" class:open type="button" onclick={() => (open = !open)} aria-expanded={open} aria-controls="sound-menu">
		<Icon name="volume" size={18} />Sound<Icon name="chevDown" size={15} />
	</button>
	{#if open}
		<div class="menu" id="sound-menu" role="group" aria-label="Sound" use:whole>
			{#if sources.length > 1}
				<label class="pick">
					<span class="name">Microphone</span>
					<select value={listen.source} onchange={(e) => listen.setSource(Number(e.currentTarget.value))}>
						{#each sources as s (s.index)}<option value={s.index}>{s.name}</option>{/each}
					</select>
				</label>
			{/if}

			<div class="volume">
				<label class="name" for="sound-volume">Volume</label>
				<input
					id="sound-volume"
					type="range"
					min="0"
					max="1.5"
					step="0.05"
					value={listen.volume}
					aria-valuetext={percent}
					oninput={(e) => listen.setVolume(Number(e.currentTarget.value))}
				/>
				<span class="mono amount">{percent}</span>
			</div>

			<label class="switch-row">
				<span class="text">
					<span class="title">Birdsong focus</span>
					<span class="hint">Reduces traffic and wind noise below 1.2 kHz.</span>
				</span>
				<input class="switch" type="checkbox" checked={listen.focus} onchange={(e) => listen.setFocus(e.currentTarget.checked)} />
			</label>

			<label class="switch-row">
				<span class="text">
					<span class="title">Even out loud and quiet</span>
					<span class="hint">Makes faint songs louder and loud ones softer.</span>
				</span>
				<input class="switch" type="checkbox" checked={listen.even} onchange={(e) => listen.setEven(e.currentTarget.checked)} />
			</label>

			<div class="pitch">
				<label class="pick">
					<span class="name">Lower the pitch</span>
					<select value={pitch} onchange={(e) => player.set('pitch', Number(e.currentTarget.value))}>
						{#each PITCHES as p (p.value)}<option value={p.value}>{p.label}</option>{/each}
					</select>
				</label>
				<p class="hint">Helps if high notes are hard for you to hear. It’s saved to your account and applies to recordings too.</p>
			</div>

			<p class="about">These only change what you hear, not what the station detects.</p>
		</div>
	{/if}
</div>

<style>
	.sound {
		position: relative;
		flex: none;
	}
	/* The button stands on the dark Live panel, in both themes. */
	.trigger {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		height: 44px;
		padding: 0 14px 0 16px;
		border: 1px solid var(--deep-line);
		border-radius: 999px;
		background: var(--deep-2);
		color: var(--on-deep);
		font-size: 14.5px;
		font-weight: 650;
		white-space: nowrap;
		transition: border-color 0.16s ease;
	}
	.trigger:hover,
	.trigger.open {
		border-color: var(--on-deep-2);
	}
	/* Short enough, with every control showing, to stand whole under its button in a small window. */
	.menu {
		position: absolute;
		top: calc(100% + 10px);
		right: 0;
		z-index: 40;
		display: flex;
		flex-direction: column;
		gap: 14px;
		width: min(380px, calc(100vw - 24px));
		max-height: calc(100dvh - 24px);
		overflow-y: auto;
		/* (Brought into view, it stops clear of the bar along the top and of the player and tabs at the foot.) */
		scroll-margin-block: 84px calc(16px + var(--player-room));
		padding: 18px;
		border: 1px solid var(--line);
		border-radius: 20px;
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
		animation: rise 0.16s ease-out;
	}
	.menu :global(:focus-visible) {
		outline-color: var(--moss);
	}
	.name,
	.menu .title {
		font-size: 14.5px;
		font-weight: 600;
		color: var(--ink);
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	/* A choice from a list: its name, and the list beside it. */
	.pick {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.pick select {
		flex: 0 1 210px;
		min-width: 0;
		height: 40px;
		padding: 0 10px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font-size: 14px;
	}
	.pitch {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.volume {
		display: flex;
		align-items: center;
		gap: 12px;
	}
	.volume input {
		flex: 1;
		min-width: 0;
		height: 28px;
		margin: 0;
		accent-color: var(--moss);
	}
	.amount {
		flex: none;
		width: 4ch;
		font-size: 13px;
		font-weight: 500;
		text-align: right;
		color: var(--ink-3);
	}
	.about {
		padding-top: 12px;
		border-top: 1px solid var(--line);
		font-size: 12.5px;
		line-height: 1.4;
		color: var(--ink-3);
	}
	@media (max-width: 1023px) {
		.menu {
			scroll-margin-block: 72px calc(98px + var(--player-room) + env(safe-area-inset-bottom));
		}
	}
	@media (max-width: 760px) {
		.trigger {
			height: 48px;
		}
		.pick select {
			height: 44px;
		}
	}
</style>
