import type { Action } from 'svelte/action';

/**
 * How a switch stands: on, off, or halfway where the things it is for differ. It is set again each
 * time the setting is read, also when it comes out the same: a press changes the switch itself, and
 * what is kept may not follow (another device was chosen before the answer came, or the station
 * said no). Left as it was pressed, the next press would do the opposite of what it looks like.
 */
export const stands: Action<HTMLInputElement, { value: unknown; varies: boolean }> = (box, now) => {
	function set(to: { value: unknown; varies: boolean }) {
		box.checked = !to.varies && !!to.value;
		box.indeterminate = to.varies;
	}
	set(now);
	return { update: set };
};
