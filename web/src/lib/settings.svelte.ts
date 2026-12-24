/**
 * Editing the station's settings: load them once, save one section at a time, and follow the
 * station as it takes the change up. A save carries the revision it started from; if someone else
 * saved in between, the newer settings come back and the change is asked for again.
 */

import { api, ApiError, type AdminSettings, type SaveResult } from './api';
import { station } from './station.svelte';

export type Editable = Omit<AdminSettings, 'revision' | 'applied_revision'>;

class SettingsEditor {
	current = $state<AdminSettings | null>(null);
	loading = $state(false);
	saving = $state(false);
	/** The settings a page was opened for couldn't be fetched. */
	failed = $state(false);
	/** What went wrong with the last save, in plain words, and which fields. */
	error = $state<string | null>(null);
	fieldErrors = $state<Record<string, string>>({});
	/** What the last save changes, and whether the station is using it yet. */
	effects = $state<SaveResult['effects']>([]);
	savedAt = $state<number | null>(null);
	#watch: ReturnType<typeof setTimeout> | null = null;
	#visit = 0;

	get applied(): boolean {
		return !!this.current && this.current.applied_revision === this.current.revision;
	}

	/** Whether the last save only changed what the app itself shows (it applies at once, listening or not). */
	get appOnly(): boolean {
		return this.effects.length > 0 && this.effects.every((e) => e.key === 'api');
	}

	async load(force = false) {
		if (this.current && !force) return;
		this.loading = true;
		try {
			this.current = await api.adminSettings();
		} finally {
			this.loading = false;
		}
	}

	/**
	 * A page that edits the settings has opened: fetch them for it, and until they are here there is
	 * nothing to edit (``current`` is null, and the page shows that it waits). True once they are.
	 * What another page had fetched isn't good enough: with it still there and the station not
	 * answering, a page showed the values it starts out with as changes nobody had made, and
	 * "Save changes" wrote those over the station's.
	 *
	 * ``fill`` puts them into the page's own form, in the same moment they are there: a form that
	 * was drawn first and filled in after was, for that instant, one with changes to save.
	 */
	async open(fill: () => void): Promise<boolean> {
		const mine = ++this.#visit;
		this.current = null;
		this.failed = false;
		this.error = null;
		this.fieldErrors = {};
		this.loading = true;
		try {
			const settings = await api.adminSettings();
			if (mine !== this.#visit) return false; // (another page has been opened since)
			this.current = settings;
			fill();
			return true;
		} catch {
			if (mine === this.#visit) this.failed = true;
			return false;
		} finally {
			if (mine === this.#visit) this.loading = false;
		}
	}

	/** A deep copy to edit, so nothing changes on screen until it's saved. */
	draft(): Editable {
		const { revision: _r, applied_revision: _a, ...rest } = structuredClone($state.snapshot(this.current!));
		return rest as Editable;
	}

	/** Save ``change`` (applied to a fresh copy of the settings). True when it was saved. */
	async save(change: (draft: Editable) => void): Promise<boolean> {
		if (!this.current) return false;
		const draft = this.draft();
		change(draft);
		this.saving = true;
		this.error = null;
		this.fieldErrors = {};
		try {
			const result = await api.saveSettings(this.current.revision, draft);
			this.current = result.settings;
			this.effects = result.effects;
			this.savedAt = Date.now();
			this.follow();
			if (result.effects.some((e) => e.key === 'api' || e.key === 'location')) void station.load(); // name, place, time zone
			return true;
		} catch (e) {
			if (e instanceof ApiError && e.status === 409 && e.body?.settings) {
				this.current = e.body.settings as AdminSettings;
				this.error = e.message;
			} else if (e instanceof ApiError && e.status === 422 && Array.isArray(e.body?.errors)) {
				const errors = e.body.errors as { field: string; message: string }[];
				this.fieldErrors = Object.fromEntries(errors.map((x) => [x.field, x.message]));
				this.error = errors.length === 1 ? errors[0].message : `${errors.length} settings need fixing.`;
			} else {
				this.error = e instanceof Error ? e.message : String(e);
			}
			return false;
		} finally {
			this.saving = false;
		}
	}

	/** After a save, check every couple of seconds (for up to half a minute) until the station uses it. */
	follow() {
		if (this.#watch) clearTimeout(this.#watch);
		const started = Date.now();
		const check = async () => {
			try {
				const latest = await api.adminSettings();
				if (this.current && latest.revision === this.current.revision) this.current.applied_revision = latest.applied_revision;
			} catch {
				/* try again */
			}
			if (!this.applied && Date.now() - started < 30_000) this.#watch = setTimeout(check, 2000);
		};
		this.#watch = setTimeout(check, 1500);
	}
}

export const settingsEditor = new SettingsEditor();
