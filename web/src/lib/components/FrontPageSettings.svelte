<script lang="ts" module>
	import type { AdminSettings } from '$lib/api';

	/** What is being edited of the station's front page (Settings → Station). */
	export interface FrontDraft {
		note: string;
		picture: 'none' | 'upload' | 'camera';
		cameraUrl: string;
		cameraUser: string;
		/** '' leaves the saved password as it is. */
		cameraPassword: string;
		forgetPassword: boolean;
		caption: string;
	}

	export const frontDraft = (s: AdminSettings): FrontDraft => ({
		note: s.front_page.note,
		picture: s.front_page.picture,
		cameraUrl: s.front_page.camera_url,
		cameraUser: s.front_page.camera_username ?? '',
		cameraPassword: '',
		forgetPassword: false,
		caption: s.front_page.caption
	});

	export const frontDirty = (d: FrontDraft, s: AdminSettings): boolean =>
		d.note.trim() !== s.front_page.note ||
		d.picture !== s.front_page.picture ||
		d.cameraUrl.trim() !== s.front_page.camera_url ||
		d.cameraUser.trim() !== (s.front_page.camera_username ?? '') ||
		d.cameraPassword !== '' ||
		d.forgetPassword ||
		d.caption.trim() !== s.front_page.caption;

	/** As the station takes it: a password of null keeps the saved one, '' forgets it. */
	export const frontToSave = (d: FrontDraft): AdminSettings['front_page'] => ({
		note: d.note.trim(),
		picture: d.picture,
		camera_url: d.cameraUrl.trim(),
		caption: d.caption.trim(),
		camera_username: d.cameraUser.trim(),
		camera_password: d.forgetPassword ? '' : d.cameraPassword === '' ? null : d.cameraPassword
	});
</script>

<script lang="ts">
	/**
	 * The station's own additions to its front page: a note for whoever opens the app, and a picture
	 * of the place (a photo, or a still the station fetches from a camera each minute). Two groups of
	 * settings, for the page that saves them (Settings → Station).
	 */
	import Icon from './Icon.svelte';
	import Note from './Note.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { api } from '$lib/api';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	let { front = $bindable(), error }: { front: FrontDraft; error: (field: string) => string | undefined } = $props();

	const saved = $derived(settingsEditor.current?.front_page ?? null);
	const passwordSet = $derived(!!saved?.camera_password_set);
	let busy = $state(false);
	let said = $state<{ ok: boolean; message: string } | null>(null);
	let picker = $state<HTMLInputElement | null>(null);
	/** Changes when the photo does, so the browser shows the new one. */
	let shown = $state(Date.now());

	const KINDS: { value: FrontDraft['picture']; label: string }[] = [
		{ value: 'none', label: 'No picture' },
		{ value: 'upload', label: 'A photo' },
		{ value: 'camera', label: 'A camera' }
	];

	async function upload(file: File | undefined) {
		if (!file) return;
		busy = true;
		said = null;
		try {
			await api.uploadPicture(file);
			await settingsEditor.load(true); // the station keeps the photo at once: follow its settings
			front.picture = 'upload';
			shown = Date.now();
			void station.load();
		} catch (e) {
			said = { ok: false, message: e instanceof Error ? e.message : String(e) };
		} finally {
			busy = false;
			if (picker) picker.value = '';
		}
	}

	async function removePhoto() {
		busy = true;
		said = null;
		try {
			await api.removePicture();
			await settingsEditor.load(true);
			front.picture = 'none';
			void station.load();
		} catch (e) {
			said = { ok: false, message: e instanceof Error ? e.message : String(e) };
		} finally {
			busy = false;
		}
	}

	async function tryCamera() {
		busy = true;
		said = null;
		try {
			said = await api.testCamera({
				url: front.cameraUrl.trim(),
				username: front.cameraUser.trim() || null,
				password: front.forgetPassword ? '' : front.cameraPassword === '' ? null : front.cameraPassword
			});
		} catch (e) {
			said = { ok: false, message: e instanceof Error ? e.message : String(e) };
		} finally {
			busy = false;
		}
	}
</script>

<SettingGroup
	title="A note on the Today page"
	titleId="note"
	lead="A few words for whoever opens the app: who looks after the station, when the feeder is filled, where your bird list lives."
>
	<div class="block stack">
		<label class="field">
			<span class="label">Note</span>
			<textarea bind:value={front.note} rows="4" maxlength="1000" placeholder="Leave it empty for no note."></textarea>
			{#if error('front_page.note')}<span class="form-error">{error('front_page.note')}</span>{/if}
			<span class="hint">
				Plain text. A blank line starts a new paragraph, and “- ” a list; **bold**, *italic*, and links as a web address or
				[words](https://example.org).
			</span>
		</label>
		{#if front.note.trim()}
			<div class="preview" role="group" aria-label="How the note will look">
				<span class="overline">As it will look</span>
				<Note text={front.note} />
			</div>
		{/if}
	</div>
</SettingGroup>

<SettingGroup
	title="A picture on the Today page"
	titleId="picture"
	lead="A photo of the place, or a still from a camera pointed at the feeder, fetched by the station each minute."
>
	<div class="block stack">
		<div class="seg" role="group" aria-label="What picture to show">
			{#each KINDS as k (k.value)}
				<button type="button" class:on={front.picture === k.value} aria-pressed={front.picture === k.value} onclick={() => ((front.picture = k.value), (said = null))}>
					{k.label}
				</button>
			{/each}
		</div>

		{#if front.picture === 'upload'}
			{#if saved?.picture === 'upload'}
				<img class="shown" src="/api/v2/station/picture?v={shown}" alt="The station, as its front page shows it now" />
			{/if}
			<div class="inline">
				<input bind:this={picker} class="visually-hidden" type="file" accept="image/jpeg,image/png,image/webp,image/gif" onchange={(e) => upload(e.currentTarget.files?.[0])} tabindex="-1" aria-hidden="true" />
				<button class="btn btn-line sm" type="button" onclick={() => picker?.click()} disabled={busy}>
					<Icon name="upload" size={15} />{busy ? 'Sending…' : saved?.picture === 'upload' ? 'Choose another photo' : 'Choose a photo'}
				</button>
				{#if saved?.picture === 'upload'}
					<button class="btn btn-quiet sm" type="button" onclick={removePhoto} disabled={busy}><Icon name="trash" size={14} />Remove it</button>
				{/if}
				<span class="hint">A JPEG, PNG or WebP of up to 8 MB. It is kept on the station as soon as you choose it.</span>
			</div>
		{:else if front.picture === 'camera'}
			<label class="field">
				<span class="label">The address of the camera’s still picture</span>
				<input bind:value={front.cameraUrl} type="url" inputmode="url" spellcheck="false" autocomplete="off" placeholder="http://camera.local/snapshot.jpg" maxlength="300" />
				{#if error('front_page.camera_url') || error('front_page')}<span class="form-error">{error('front_page.camera_url') ?? error('front_page')}</span>{/if}
				<span class="hint">
					Most cameras have one (often called a snapshot); the camera’s manual gives it. The station fetches it over your own network, so it
					needn’t be reachable from anywhere else.
				</span>
			</label>
			<div class="field-row">
				<label class="field">
					<span class="label">User name <span class="optional">if it asks for one</span></span>
					<input bind:value={front.cameraUser} autocomplete="off" spellcheck="false" maxlength="120" />
				</label>
				<label class="field">
					<span class="label">Password</span>
					<input
						bind:value={front.cameraPassword}
						type="password"
						autocomplete="new-password"
						maxlength="200"
						placeholder={passwordSet && !front.forgetPassword ? 'Saved (type to change)' : ''}
					/>
				</label>
			</div>
			<div class="inline">
				<button class="btn btn-line sm" type="button" onclick={tryCamera} disabled={busy || !front.cameraUrl.trim()}>
					<Icon name="refresh" size={15} />{busy ? 'Asking the camera…' : 'Try it'}
				</button>
				{#if passwordSet && !front.forgetPassword}
					<button class="btn btn-quiet sm" type="button" onclick={() => ((front.forgetPassword = true), (front.cameraPassword = ''))}>Forget the saved password</button>
				{:else if front.forgetPassword}
					<span class="hint">The password will be forgotten when you save.</span>
				{/if}
			</div>
		{/if}
		{#if said}<p class="probe" class:ok={said.ok} role="status">{said.message}</p>{/if}

		{#if front.picture !== 'none'}
			<label class="field">
				<span class="label">Caption <span class="optional">if you like</span></span>
				<input bind:value={front.caption} maxlength="120" placeholder="The feeder by the maple" />
			</label>
		{/if}
	</div>
</SettingGroup>

<style>
	.stack {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.optional {
		font-weight: 400;
		color: var(--ink-3);
	}
	.preview {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 14px 16px;
		border: 1px solid var(--line);
		border-radius: 14px;
		background: var(--paper);
	}
	.seg {
		align-self: flex-start;
	}
	.seg button {
		min-height: 36px;
	}
	.shown {
		display: block;
		max-width: min(100%, 360px);
		max-height: 240px;
		border-radius: 14px;
		border: 1px solid var(--line);
		object-fit: cover;
	}
	.inline {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 12px;
	}
	.probe {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
		line-height: 1.45;
	}
	.probe.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	@media (max-width: 600px) {
		.seg button {
			min-height: 44px;
		}
	}
</style>
