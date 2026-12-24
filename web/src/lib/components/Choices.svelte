<script lang="ts" module>
	/** The switches of the list, in the order they are shown. */
	export type Choice = 'photos' | 'weather' | 'expected' | 'voices' | 'check' | 'live' | 'sounds' | 'automatic';
</script>

<script lang="ts">
	/**
	 * The settings people turn on and off most, in one list: shown as a station is set up, and as
	 * one that has moved is first opened, so nobody has to go looking through Settings for them.
	 * Each is the switch Settings has, under the name it has there, and stands as the station has
	 * it now. Nothing changes until the page showing the list saves it (``save``), and then only
	 * what was changed here.
	 *
	 * Each says whether it is recommended or only there for whoever wants it, the recommended ones
	 * first: that is advice, and stays the same whichever way the switch stands.
	 *
	 * On a station that has moved, a switch that is on here and was off in the app before says so:
	 * those are the ones its owner didn't choose.
	 */
	import { onMount } from 'svelte';
	import SettingsWaiting from './SettingsWaiting.svelte';
	import { api, type AdminSettings } from '$lib/api';
	import { oldApp } from '$lib/oldapp';
	import { photos } from '$lib/photos.svelte';
	import { settingsEditor, type Editable } from '$lib/settings.svelte';

	let {
		moved = false
	}: {
		/** The station has moved from another app: say which switches were off there. */
		moved?: boolean;
	} = $props();

	const ROWS: { key: Choice; title: string; recommended: boolean; hint: string }[] = [
		{ key: 'photos', recommended: true, title: 'Show a photo of each bird', hint: 'One per bird, from Wikipedia and Wikimedia Commons, with the photographer’s credit.' },
		{ key: 'weather', recommended: true, title: 'Keep a record of the weather here', hint: 'Hourly, from Open-Meteo (told the place to about a kilometer, nothing else), for Insights.' },
		{ key: 'expected', recommended: true, title: 'Set aside birds that are unlikely here', hint: 'A bird hardly anyone reports near here at that time of year isn’t counted, however sure the sound was. It is kept, in Review. A bird from another part of the world isn’t listened for.' },
		{ key: 'voices', recommended: true, title: 'Leave out recordings with voices', hint: 'When someone is talking, detections around it are dropped and no recording is kept.' },
		{ key: 'check', recommended: true, title: 'Look for a newer version every night', hint: 'Asks GitHub for the newest version’s number. Nothing about your station is sent.' },
		{ key: 'live', recommended: false, title: 'Let people hear the microphone', hint: 'The Live page plays the yard as it sounds now, to people signed in.' },
		{ key: 'sounds', recommended: false, title: 'Note other sounds', hint: 'Dogs, engines, sirens and the like, in a list of their own. Never counted as birds.' },
		{ key: 'automatic', recommended: false, title: 'Install updates automatically', hint: 'That night, with a backup first, and undone by itself if it doesn’t start well.' }
	];

	/** How the station has each of them. */
	const read = (s: AdminSettings): Record<Choice, boolean> => ({
		photos: s.photos,
		weather: s.weather,
		expected: s.detection.aside_under > 0,
		voices: s.detection.privacy_threshold > 0,
		sounds: s.detection.other_sounds,
		live: s.live_audio,
		check: s.updates.check,
		automatic: s.updates.check && s.updates.automatic
	});
	const WRITE: Record<Choice, (d: Editable, on: boolean) => void> = {
		photos: (d, on) => (d.photos = on),
		weather: (d, on) => (d.weather = on),
		// (Back on, the line is where it was, or where a station comes with it; never above the other line.)
		expected: (d, on) => (d.detection.aside_under = on ? Math.min(d.detection.aside_under || 0.1, d.detection.counts_from) : 0),
		// (Back on, it is as strict as it was, or as a station comes.)
		voices: (d, on) => (d.detection.privacy_threshold = on ? d.detection.privacy_threshold || 0.1 : 0),
		sounds: (d, on) => (d.detection.other_sounds = on),
		live: (d, on) => (d.live_audio = on),
		check: (d, on) => (d.updates.check = on),
		automatic: (d, on) => (d.updates.automatic = on)
	};

	let on = $state<Record<Choice, boolean> | null>(null);
	/** Switched on here, and off in the app the station moved from. */
	let wasOff = $state<Choice[]>([]);

	const open = async () => {
		if (!(await settingsEditor.open(() => (on = read(settingsEditor.current!))))) return;
		if (!moved) return;
		try {
			const left = (await api.moved()).settled?.left ?? [];
			// (What the station kept on although the old app had it off, by the switch it is here.)
			const kept: Record<string, Choice> = { photos: 'photos', weather: 'weather', updates: 'automatic' };
			wasOff = left.flatMap((p) => (kept[p.key] ? [kept[p.key]] : []));
		} catch {
			/* (the list is whole without it) */
		}
	};
	onMount(() => void open());

	const old = $derived(oldApp());
	const placed = $derived(settingsEditor.current?.location.latitude != null && settingsEditor.current?.location.longitude != null);
	// Updates can't be installed without being looked for.
	const shown = (key: Choice) => !!on && (key === 'automatic' ? on.check && on.automatic : on[key]);
	const hint = (r: (typeof ROWS)[number]) => (r.key === 'weather' && !placed ? 'It starts by itself once the station has its place.' : r.hint);

	/** Save what was changed here. True when the station has it (or nothing was changed). */
	export async function save(): Promise<boolean> {
		const s = settingsEditor.current;
		if (!s || !on) return false;
		const was = read(s);
		const changed = ROWS.map((r) => r.key).filter((k) => shown(k) !== was[k]);
		if (!changed.length) return true;
		const ok = await settingsEditor.save((d) => {
			for (const k of changed) WRITE[k](d, shown(k));
		});
		if (ok && changed.includes('photos')) void photos.load(true);
		return ok;
	}
</script>

{#if !on}
	<SettingsWaiting again={open} tall={464} />
{:else}
	<ul class="choices">
		{#each ROWS as r (r.key)}
			<li>
				<label class="switch-row">
					<span class="text">
						<span class="title">
							{r.title}
							<span class="tag" class:rec={r.recommended}>{r.recommended ? 'Recommended' : 'Optional'}</span>
							{#if wasOff.includes(r.key) && shown(r.key)}<span class="tag was">Was off in {old}</span>{/if}
						</span>
						<span class="hint">{hint(r)}</span>
					</span>
					{#if r.key === 'automatic'}
						<input class="switch" type="checkbox" checked={shown(r.key)} disabled={!on.check} onchange={(e) => (on!.automatic = e.currentTarget.checked)} />
					{:else}
						<input class="switch" type="checkbox" bind:checked={on[r.key]} />
					{/if}
				</label>
			</li>
		{/each}
	</ul>
{/if}

<style>
	.choices {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.choices li {
		padding: 8px 0;
		border-top: 1px solid var(--line);
	}
	/* The list opens the card and closes it: nothing is above its first line or under its last. */
	.choices li:first-child {
		padding-top: 0;
		border-top: 0;
	}
	.choices li:last-child {
		padding-bottom: 0;
	}
	.title {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 4px 8px;
	}
	/* Beside the name: the advice (green for recommended, plain for optional), and on a station that
	   has moved, what was off before (outlined: a fact about then, not advice). */
	.tag {
		padding: 1px 8px;
		border: 1px solid transparent;
		border-radius: 999px;
		background: var(--sunken);
		font-size: 12px;
		font-weight: 600;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.tag.rec {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.tag.was {
		border-color: var(--line-2);
		background: none;
	}
</style>
