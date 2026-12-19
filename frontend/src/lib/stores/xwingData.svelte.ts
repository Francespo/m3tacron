
/**
 * Reactive store for X-Wing game data from xwing-data2 and xwing-data2-legacy.
 * Loads the pre-generated monolithic manifest (xwing-data.json).
 */

import { version } from '$app/environment';

export type XWingSource = 'xwa' | 'legacy';

export interface XWingStat {
    type: string;
    value: number;
    arc?: string;
}

export interface XWingAction {
    type: string;
    difficulty: string;
    linked?: XWingAction;
}

export interface XWingPilot {
    name: string;
    xws: string;
    initiative: number;
    ability?: string;
    shipAbility?: {
        name: string;
        text: string;
    };
    image?: string;
    artwork?: string;
    caption?: string;
    limited: number;
    cost?: number; 
    loadout?: number; 
    ship: string; // XWS of ship
    faction: string; // XWS of faction
    force?: {
        value: number;
        recovers: number;
        side: string[];
    };
    charges?: {
        value: number;
        recovers: number;
    };
    slots?: string[];
}

export interface XWingShip {
    name: string;
    xws: string;
    size: string;
    stats: XWingStat[];
    actions: XWingAction[];
    /** Some manifests keep pilots inside ship, but our unified manifest separates them. Optional here. */
    pilots?: any[]; 
    icon?: string;
    factions: string[];
    /** Epic-only ships (no standard-legal pilots). Used by the ships page
     *  epic toggle: only shown when "Include Epic" is on. */
    epic?: boolean;
}

export interface XWingUpgrade {
    name: string;
    xws: string;
    limited: number;
    sides: {
        title: string;
        type: string;
        ability?: string;
        image?: string;
        artwork?: string;
        attack?: {
            arc: string;
            value: number;
            minrange: number;
            maxrange: number;
        };
        actions?: XWingAction[];
        grants?: { type: string; value: any }[];
        slots?: string[];
    }[];
    cost?: { value: number };
}

export interface XWingDataManifest {
    ships: Record<string, XWingShip>;
    pilots: Record<string, XWingPilot>;
    upgrades: Record<string, XWingUpgrade>;
}

export const PACK_INFO_MAP: Record<string, { pack: string }> = {
    'armedanddangerous': { pack: 'Armed and Dangerous' },
    'evacuationofdqar': { pack: 'Evacuation of D\'QAR' },
    'battleoverendor': { pack: 'Battle Over Endor' },
    'battleofyavin': { pack: 'Battle of Yavin' },
    'siegeofcoruscant': { pack: 'Siege of Coruscant' },
    'alphastrike': { pack: 'Alpha Strike' },
};

export function getPackNameFromXws(xws: string): string | null {
    if (!xws) return null;
    const lower = xws.toLowerCase();
    for (const [key, info] of Object.entries(PACK_INFO_MAP)) {
        if (lower.includes(key)) {
            return info.pack;
        }
    }
    return null;
}

class XwingDataStore {
    currentSource = $state<XWingSource>('xwa');

    // Data containers
    // Note: Svelte 5 reactivity with Map/Set requires reassignment or using specific reactive structure.
    // For simplicity, we just store the raw object which is deeply reactive if declared with $state?
    // Actually, $state(new Map()) works but mutations need to be tracked. 
    // Let's store the whole manifest object as state.
    data = $state<Record<XWingSource, XWingDataManifest | null>>({
        xwa: null,
        legacy: null
    });

    pilotCountByShip = $state<Record<XWingSource, Record<string, number> | null>>({
        xwa: null,
        legacy: null,
    });

    loading = $state(false);
    error = $state<string | null>(null);

    constructor() {
    }

    /**
     * Set the active data source.
     */
    async setSource(source: XWingSource) {
        const sameSource = this.currentSource === source;
        this.currentSource = source;

        // Even if the source did not change, ensure data exists.
        // This covers first render where default source is already "xwa".
        if (!this.data[source]) {
            await this.init(source);
        }

        if (sameSource) return;
    }

    /**
     * Initialize the store for a specific source by loading its manifest.
     */
    async init(source: XWingSource = this.currentSource) {
        if (this.data[source]) return;

        this.loading = true;
        try {
            const basePath = source === 'xwa' ? '/data-xwa' : '/data-legacy';
            // Version the manifest URL with the app build. The file path is
            // stable across deploys, so a browser can keep serving a stale
            // copy (and stale point costs) after a game-data sync otherwise.
            const response = await fetch(
                `${basePath}/xwing-data.json?v=${encodeURIComponent(version)}`
            );
            if (!response.ok) throw new Error(`Failed to load ${source} data`);
            const json = await response.json();

            this.data[source] = json;

            // Build pilot count map eagerly so getPilotCountByShip()
            // never mutates $state inside a template expression.
            const counts: Record<string, number> = {};
            const pilots = (json as any).pilots ?? {};
            for (const pilot of Object.values(pilots) as XWingPilot[]) {
                const ship = pilot?.ship;
                if (!ship) continue;
                counts[ship] = (counts[ship] ?? 0) + 1;
            }
            this.pilotCountByShip[source] = counts;
        } catch (e: unknown) {
            const message = e instanceof Error ? e.message : String(e);
            this.error = message;
            console.error(`XwingDataStore init error (${source}):`, e);
        } finally {
            this.loading = false;
        }
    }

    private getData(source: XWingSource = this.currentSource) {
        return this.data[source];
    }

    /**
     * Get ship details by XWS.
     */
    getShip(xws: string): XWingShip | null {
        const d = this.getData();
        if (!d || !d.ships) return null;
        return d.ships[xws] ?? null;
    }

    /**
     * Get pilot details by XWS.
     */
    getPilot(xws: string): (XWingPilot & { pack?: string }) | null {
        const d = this.getData();
        if (!d || !d.pilots) return null;
        if (!xws) return null;

        const pack = getPackNameFromXws(xws);

        if (d.pilots[xws]) {
            const p = d.pilots[xws];
            return pack && !(p as any).pack ? { ...p, pack } : p;
        }

        const suffixes = [
            '-armedanddangerous',
            '-evacuationofdqar',
            '-battleoverendor',
            '-battleofyavin',
            '-siegeofcoruscant',
            '-alphastrike',
            '-lsl'
        ];

        let cleanId = xws;
        for (const suf of suffixes) {
            if (cleanId.endsWith(suf)) {
                cleanId = cleanId.slice(0, -suf.length);
            }
        }

        if (d.pilots[cleanId]) {
            const basePilot = d.pilots[cleanId];
            return {
                ...basePilot,
                xws,
                pack: pack ?? undefined
            };
        }

        return null;
    }

    /**
     * Get upgrade details by XWS.
     */
    getUpgrade(xws: string): XWingUpgrade | null {
        const d = this.getData();
        if (!d || !d.upgrades) return null;
        if (!xws) return null;

        if (d.upgrades[xws]) {
            return d.upgrades[xws];
        }

        const suffixes = [
            '-armedanddangerous',
            '-evacuationofdqar',
            '-battleoverendor',
            '-battleofyavin',
            '-siegeofcoruscant',
            '-alphastrike',
            '-lsl'
        ];

        let cleanId = xws;
        for (const suf of suffixes) {
            if (cleanId.endsWith(suf)) {
                cleanId = cleanId.slice(0, -suf.length);
            }
        }

        if (d.upgrades[cleanId]) {
            return {
                ...d.upgrades[cleanId],
                xws
            };
        }

        // Alias fallbacks: builders emit bare `garsaxon` for the Gar Saxon
        // crew upgrade while XWA stores the crew as `garsaxon-crew` (the bare
        // id is the pilot there). Also try the generic `-crew` suffix on
        // either spelling when that candidate exists in the manifest.
        const aliasCandidates = new Set<string>();
        if (xws === 'garsaxon' || cleanId === 'garsaxon') aliasCandidates.add('garsaxon-crew');
        if (xws === 'garsaxon-crew' || cleanId === 'garsaxon-crew') aliasCandidates.add('garsaxon');
        if (cleanId.endsWith('-crew')) {
            aliasCandidates.add(cleanId.slice(0, -'-crew'.length));
        } else if (cleanId) {
            aliasCandidates.add(`${cleanId}-crew`);
        }
        if (xws.endsWith('-crew')) {
            aliasCandidates.add(xws.slice(0, -'-crew'.length));
        } else if (xws) {
            aliasCandidates.add(`${xws}-crew`);
        }
        for (const candidate of aliasCandidates) {
            if (candidate && d.upgrades[candidate]) {
                return {
                    ...d.upgrades[candidate],
                    xws
                };
            }
        }

        return null;
    }

    /**
     * Get number of pilots for a ship/chassis XWS.
     * The map is built eagerly during init(), so this is a pure read.
     */
    getPilotCountByShip(shipXws: string, source: XWingSource = this.currentSource): number {
        return this.pilotCountByShip[source]?.[shipXws] ?? 0;
    }

    /**
     * Get number of pilots for a ship filtered by faction.
     * When faction is null/"all"/"unknown" the total is returned.
     */
    getPilotCountByShipForFaction(
        shipXws: string,
        faction: string | null,
        source: XWingSource = this.currentSource,
    ): number {
        if (!faction || faction === "all" || faction.toLowerCase() === "unknown") {
            return this.getPilotCountByShip(shipXws, source);
        }
        const data = this.data[source];
        if (!data?.pilots) return 0;
        const normWanted = faction.toLowerCase().replace(/[\s-]/g, "");
        let count = 0;
        for (const pilot of Object.values(data.pilots) as XWingPilot[]) {
            if (pilot.ship !== shipXws) continue;
            const pf = (pilot.faction ?? "").toLowerCase().replace(/[\s-]/g, "");
            if (pf === normWanted) count++;
        }
        return count;
    }
}

export const xwingData = new XwingDataStore();
