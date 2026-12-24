/**
 * Copy text for pasting somewhere else. A station opened over plain http on the home network gets no
 * clipboard from the browser, so the older way is tried as well. False when neither worked: show the
 * text for copying by hand. Inside a dialog, say which (``within``): what is outside one can't be
 * selected while it is open.
 */
export async function copyText(text: string, within: HTMLElement = document.body): Promise<boolean> {
	try {
		if (window.isSecureContext && navigator.clipboard) {
			await navigator.clipboard.writeText(text);
			return true;
		}
	} catch {
		/* try the older way */
	}
	const area = document.createElement('textarea');
	area.value = text;
	area.setAttribute('readonly', '');
	area.style.position = 'fixed';
	area.style.top = '0';
	area.style.opacity = '0';
	within.appendChild(area);
	area.select();
	let done = false;
	try {
		done = document.execCommand('copy');
	} catch {
		done = false;
	}
	area.remove();
	return done;
}
