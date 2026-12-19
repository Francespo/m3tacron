/** Clipboard helper with a legacy fallback for browsers without async clipboard. */
export async function writeClipboard(text: string): Promise<boolean> {
	try {
		if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
			await navigator.clipboard.writeText(text);
			return true;
		}
	} catch {
		// fall through to legacy copy
	}
	try {
		const el = document.createElement('textarea');
		el.value = text;
		el.style.position = 'fixed';
		el.style.opacity = '0';
		document.body.appendChild(el);
		el.select();
		const ok = document.execCommand('copy');
		el.remove();
		return ok;
	} catch {
		return false;
	}
}
