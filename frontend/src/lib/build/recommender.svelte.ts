/**
 * Session-local recommender UI state for /build. Keeps shown loadout
 * signatures and seed counters per pilot so Regenerate can request new
 * combinations without persisting anything server-side.
 */
class RecommenderSessionState {
	loadoutExcludes = $state<Record<string, string[]>>({});
	loadoutSeeds = $state<Record<string, number>>({});

	excludesFor(pilotId: string): string[] {
		return this.loadoutExcludes[pilotId] ?? [];
	}

	seedFor(pilotId: string): number {
		return this.loadoutSeeds[pilotId] ?? 0;
	}

	addExcludes(pilotId: string, signatures: string[]): void {
		const current = this.loadoutExcludes[pilotId] ?? [];
		const merged = [...current];
		for (const signature of signatures) {
			if (signature && !merged.includes(signature)) merged.push(signature);
		}
		this.loadoutExcludes = { ...this.loadoutExcludes, [pilotId]: merged };
	}

	bumpSeed(pilotId: string): number {
		const next = (this.loadoutSeeds[pilotId] ?? 0) + 1;
		this.loadoutSeeds = { ...this.loadoutSeeds, [pilotId]: next };
		return next;
	}
}

export const recommenderSession = new RecommenderSessionState();
