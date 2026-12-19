/**
 * Local-only card collection (localStorage). Isolated from the global
 * analytics filter stores and safe for SSR.
 */

const STORAGE_KEY = 'm3tacron.build.collection.v1';

type CardKind = 'pilot' | 'upgrade';

function readStorage(): {
	pilots: Record<string, boolean>;
	upgrades: Record<string, boolean>;
	ownedOnly: boolean;
} {
	const empty = { pilots: {}, upgrades: {}, ownedOnly: false };
	if (typeof localStorage === 'undefined') return empty;
	try {
		const raw = localStorage.getItem(STORAGE_KEY);
		if (!raw) return empty;
		const parsed = JSON.parse(raw) as {
			pilots?: string[];
			upgrades?: string[];
			owned_only?: boolean;
		};
		const pilots: Record<string, boolean> = {};
		const upgrades: Record<string, boolean> = {};
		for (const id of Array.isArray(parsed.pilots) ? parsed.pilots : []) {
			if (typeof id === 'string') pilots[id] = true;
		}
		for (const id of Array.isArray(parsed.upgrades) ? parsed.upgrades : []) {
			if (typeof id === 'string') upgrades[id] = true;
		}
		return { pilots, upgrades, ownedOnly: parsed.owned_only === true };
	} catch {
		return empty;
	}
}

class CollectionStore {
	pilots = $state<Record<string, boolean>>({});
	upgrades = $state<Record<string, boolean>>({});
	ownedOnly = $state<boolean>(false);
	loaded = $state<boolean>(false);

	ensureLoaded(): void {
		if (this.loaded) return;
		this.loaded = true;
		const saved = readStorage();
		this.pilots = saved.pilots;
		this.upgrades = saved.upgrades;
		this.ownedOnly = saved.ownedOnly;
	}

	private persist(): void {
		if (typeof localStorage === 'undefined') return;
		try {
			localStorage.setItem(
				STORAGE_KEY,
				JSON.stringify({
					version: 1,
					owned_only: this.ownedOnly,
					pilots: Object.keys(this.pilots).filter((id) => this.pilots[id]),
					upgrades: Object.keys(this.upgrades).filter((id) => this.upgrades[id]),
				}),
			);
		} catch {
			// localStorage may be unavailable (private mode/quota); keep in-memory state.
		}
	}

	isOwned(kind: CardKind, id: string): boolean {
		return kind === 'pilot' ? this.pilots[id] === true : this.upgrades[id] === true;
	}

	toggleOwned(kind: CardKind, id: string, event?: Event): void {
		this.ensureLoaded();
		const target = event?.target as HTMLInputElement | null;
		const next = target ? target.checked : !this.isOwned(kind, id);
		if (kind === 'pilot') {
			this.pilots = { ...this.pilots, [id]: next };
		} else {
			this.upgrades = { ...this.upgrades, [id]: next };
		}
		this.persist();
	}

	setOwnedOnly(value: boolean): void {
		this.ensureLoaded();
		this.ownedOnly = value;
		this.persist();
	}

	ownedCount(kind: CardKind): number {
		const record = kind === 'pilot' ? this.pilots : this.upgrades;
		return Object.values(record).filter(Boolean).length;
	}
}

export const collection = new CollectionStore();
