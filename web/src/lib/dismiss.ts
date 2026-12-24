/**
 * For a small menu or panel that opens from a button: it closes on a click anywhere outside it
 * and on Esc. Put on the element that holds both the button and the panel.
 */
export function dismissable(node: HTMLElement, close: () => void) {
	const away = (e: MouseEvent) => {
		if (!e.composedPath().includes(node)) close();
	};
	const esc = (e: KeyboardEvent) => {
		if (e.key === 'Escape') close();
	};
	document.addEventListener('click', away);
	document.addEventListener('keydown', esc);
	return {
		update(next: () => void) {
			close = next;
		},
		destroy() {
			document.removeEventListener('click', away);
			document.removeEventListener('keydown', esc);
		}
	};
}
