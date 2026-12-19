import type { PageLoad } from './$types';
import { API_BASE } from '$lib/api';
import { decodeShareD } from '$lib/build/codec';
import type { BuildCatalog, BuildConfig, SquadDocument } from '$lib/build/types';

export const load: PageLoad = async ({ fetch, url }) => {
	url.search; // re-run when query params (including d=) change

	const catalogPromise = fetch(`${API_BASE}/build/catalog?format=standard_xwa`);
	const configPromise = fetch(`${API_BASE}/build/config`);

	let catalog: BuildCatalog | null = null;
	let config: BuildConfig | null = null;
	let error = '';

	try {
		const response = await catalogPromise;
		if (!response.ok) {
			throw new Error(`Builder catalog request failed (${response.status})`);
		}
		catalog = (await response.json()) as BuildCatalog;
	} catch (e) {
		error = e instanceof Error ? e.message : 'Could not load the builder catalog.';
	}

	try {
		const response = await configPromise;
		if (response.ok) {
			config = (await response.json()) as BuildConfig;
		}
	} catch {
		config = null;
	}

	let initialSquad: SquadDocument | null = null;
	let initialNotice = '';
	const d = url.searchParams.get('d');
	if (catalog && d) {
		try {
			initialSquad = decodeShareD(d, catalog);
		} catch (e) {
			initialNotice = `Could not load shared squad: ${e instanceof Error ? e.message : String(e)}`;
		}
	}

	return {
		catalog,
		config,
		error,
		initialSquad,
		initialNotice,
	};
};
