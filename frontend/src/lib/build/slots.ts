/**
 * Slot normalization for the squad builder (mirrors backend/build/slots.py).
 * XWA data names the bar slot "Payload" while upgrades still use "Device".
 */

export const WILDCARD_HARDPOINT_SLOT = '__wildcard_hardpoint__';
export const WILDCARD_VERSATILE_SLOT = '__wildcard_versatile__';

export function isWildcardSlot(slot: string | null | undefined): boolean {
	return slot === WILDCARD_HARDPOINT_SLOT || slot === WILDCARD_VERSATILE_SLOT;
}

export function slotDisplayLabel(slot: string | null | undefined): string {
	if (isWildcardSlot(slot)) return 'Hardpoint';
	return canonicalSlot(slot);
}

const CANONICAL_SLOTS: Record<string, string> = {
	astromech: 'Astromech',
	cannon: 'Cannon',
	cargo: 'Cargo',
	command: 'Command',
	configuration: 'Configuration',
	config: 'Configuration',
	crew: 'Crew',
	device: 'Payload',
	payload: 'Payload',
	forcepower: 'Force Power',
	'force-power': 'Force Power',
	'force power': 'Force Power',
	gunner: 'Gunner',
	hardpoint: 'Hardpoint',
	hyperdrive: 'Hyperdrive',
	illicit: 'Illicit',
	missile: 'Missile',
	modification: 'Modification',
	sensor: 'Sensor',
	tacticalrelay: 'Tactical Relay',
	'tactical-relay': 'Tactical Relay',
	'tactical relay': 'Tactical Relay',
	talent: 'Talent',
	team: 'Team',
	tech: 'Tech',
	title: 'Title',
	torpedo: 'Torpedo',
	turret: 'Turret',
};

const SLOT_XWS_KEYS: Record<string, string> = {
	astromech: 'astromech',
	cannon: 'cannon',
	cargo: 'cargo',
	command: 'command',
	configuration: 'configuration',
	crew: 'crew',
	payload: 'device',
	'force power': 'force-power',
	gunner: 'gunner',
	hardpoint: 'hardpoint',
	hyperdrive: 'hyperdrive',
	illicit: 'illicit',
	missile: 'missile',
	modification: 'modification',
	sensor: 'sensor',
	'tactical relay': 'tactical-relay',
	talent: 'talent',
	team: 'team',
	tech: 'tech',
	title: 'title',
	torpedo: 'torpedo',
	turret: 'turret',
};

function compactKey(value: string | null | undefined): string {
	return String(value ?? '')
		.trim()
		.toLowerCase()
		.replace(/[^a-z0-9]/g, '');
}

export function canonicalSlot(slot: string | null | undefined): string {
	if (!slot) return '';
	const raw = String(slot).trim();
	const values = Object.values(CANONICAL_SLOTS);
	if (values.includes(raw)) return raw;
	const compact = compactKey(raw);
	for (const [key, canonical] of Object.entries(CANONICAL_SLOTS)) {
		if (compactKey(key) === compact) return canonical;
	}
	return raw ? raw.charAt(0).toUpperCase() + raw.slice(1) : '';
}

export function slotXwsKey(slot: string | null | undefined): string {
	if (isWildcardSlot(slot)) return 'hardpoint';
	const canonical = canonicalSlot(slot);
	const key = SLOT_XWS_KEYS[canonical.toLowerCase()];
	if (key) return key;
	return compactKey(canonical) || 'unknown';
}

export function slotLookupKey(slot: string | null | undefined): string {
	return compactKey(canonicalSlot(slot));
}

/** Map a canonical/data slot name to a StatIcon type string. */
export function slotIconType(slot: string | null | undefined): string {
	const canonical = canonicalSlot(slot);
	switch (canonical) {
		case 'Force Power':
			return 'forcepower';
		case 'Tactical Relay':
			return 'tacticalrelay';
		case 'Payload':
			return 'device';
		case 'Configuration':
			return 'configuration';
		default:
			return compactKey(canonical) || 'modification';
	}
}

/** Direct xwing-miniatures-font CSS class suffix for a slot. */
export function slotFontClass(slot: string | null | undefined): string {
	if (isWildcardSlot(slot)) return 'hardpoint';
	const canonical = canonicalSlot(slot);
	switch (canonical) {
		case 'Configuration':
			return 'config';
		case 'Payload':
			return 'device';
		case 'Force Power':
			return 'forcepower';
		case 'Tactical Relay':
			return 'tacticalrelay';
		case 'Hyperdrive':
			return 'hardpoint';
		default:
			return compactKey(canonical) || 'modification';
	}
}

export const SLOT_ORDER = [
	'Astromech',
	'Cannon',
	'Cargo',
	'Command',
	'Configuration',
	'Crew',
	'Gunner',
	'Hardpoint',
	'Hyperdrive',
	'Illicit',
	'Missile',
	'Modification',
	'Payload',
	'Sensor',
	'Tactical Relay',
	'Talent',
	'Team',
	'Tech',
	'Title',
	'Torpedo',
	'Turret',
	'Force Power',
];

export function sortSlots(slots: string[]): string[] {
	return [...slots].sort((a, b) => {
		const ia = SLOT_ORDER.indexOf(canonicalSlot(a));
		const ib = SLOT_ORDER.indexOf(canonicalSlot(b));
		if (ia !== -1 && ib !== -1) return ia - ib;
		if (ia !== -1) return -1;
		if (ib !== -1) return 1;
		return a.localeCompare(b);
	});
}
