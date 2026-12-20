/**
 * Client-side mirror of backend/build/rules.py for instant builder feedback.
 * The backend POST /api/build/validate endpoint remains the authority for
 * imported/validated squads; keep both implementations in sync.
 */
import type {
	BuildCatalog,
	CatalogPilot,
	CatalogUpgrade,
	PilotValidationResult,
	SquadDocument,
	ValidationIssue,
	ValidationResult,
} from './types';
import {
	canonicalSlot,
	slotLookupKey,
	slotXwsKey,
	WILDCARD_HARDPOINT_SLOT,
	WILDCARD_VERSATILE_SLOT,
} from './slots';

const FORMAT_ID = 'standard_xwa';
const FALLBACK_BUDGET = 50;
const FALLBACK_MIN_POINTS = 46;
const FALLBACK_MIN_SHIPS = 3;
const FALLBACK_MAX_SHIPS = 8;

const KNOWN_FACTIONS = new Set([
	'rebelalliance',
	'galacticempire',
	'scumandvillainy',
	'resistance',
	'firstorder',
	'galacticrepublic',
	'separatistalliance',
]);

function normName(name: unknown): string {
	return String(name ?? '')
		.trim()
		.toLowerCase()
		.replace(/\s+/g, ' ');
}

function normText(value: unknown): string {
	return String(value ?? '').trim().toLowerCase();
}

export function normalizeFaction(value: unknown): string {
	const raw = String(value ?? '').trim();
	if (!raw) return '';
	const normalized = raw.toLowerCase().replace(/ /g, '').replace(/-/g, '').replace(/_/g, '');
	if (KNOWN_FACTIONS.has(normalized)) return normalized;
	const aliases: Array<[string, string]> = [
		['rebel', 'rebelalliance'],
		['imperial', 'galacticempire'],
		['empire', 'galacticempire'],
		['scum', 'scumandvillainy'],
		['separatist', 'separatistalliance'],
		['republic', 'galacticrepublic'],
		['firstorder', 'firstorder'],
		['resistance', 'resistance'],
	];
	for (const [alias, faction] of aliases) {
		if (normalized.includes(alias)) return faction;
	}
	return normalized;
}

export function isKnownFaction(value: unknown): boolean {
	const raw = String(value ?? '').trim();
	if (!raw) return false;
	return KNOWN_FACTIONS.has(normalizeFaction(raw));
}

export function asInt(value: unknown, fallback = 0): number {
	if (typeof value === 'object' && value !== null && 'value' in value) {
		return asInt((value as { value: unknown }).value, fallback);
	}
	const num = Number(value);
	return Number.isFinite(num) ? Math.trunc(num) : fallback;
}

function makeIssue(
	code: string,
	message: string,
	path = '',
	pilot_index: number | null = null,
	card_id: string | null = null,
	requirements: string[] | null = null,
): ValidationIssue {
	return {
		code,
		message,
		path,
		pilot_index,
		card_id,
		requirements: requirements ? [...requirements] : [],
	};
}

export function upgradeSlotOptions(card: CatalogUpgrade | null | undefined): string[][] {
	if (!card) return [];
	const options: string[][] = [];
	const seen = new Set<string>();
	for (const option of card.slot_options ?? []) {
		const normalized = (option ?? []).map((s) => canonicalSlot(s)).filter(Boolean);
		if (!normalized.length) continue;
		const key = normalized.join('|');
		if (seen.has(key)) continue;
		seen.add(key);
		options.push(normalized);
	}
	if (!options.length && card.slots?.length) {
		const normalized = card.slots.map((s) => canonicalSlot(s)).filter(Boolean);
		if (normalized.length) options.push(normalized);
	}
	return options;
}

export function upgradeSlotGrants(card: CatalogUpgrade | null | undefined): Array<[string, number]> {
	const grants: Array<[string, number]> = [];
	const seen = new Set<string>();
	for (const grant of card?.slot_grants ?? []) {
		const slot = canonicalSlot(grant?.slot);
		if (!slot) continue;
		const amount = asInt(grant.amount, 1);
		const key = `${slot}|${amount}`;
		if (seen.has(key)) continue;
		seen.add(key);
		grants.push([slot, amount]);
	}
	return grants;
}

function upgradeTypes(card: CatalogUpgrade): Set<string> {
	const values = new Set<string>();
	if (card.type) values.add(slotLookupKey(card.type));
	for (const side of card.sides ?? []) {
		if (side?.type) values.add(slotLookupKey(side.type));
		for (const slot of side?.slots ?? []) values.add(slotLookupKey(slot));
	}
	for (const slot of card.slots ?? []) values.add(slotLookupKey(slot));
	for (const option of card.slot_options ?? []) {
		for (const slot of option ?? []) values.add(slotLookupKey(slot));
	}
	values.delete('');
	return values;
}

function parseThreshold(expr: unknown): [string, number] | null {
	const text = String(expr ?? '').trim().toUpperCase();
	const match = /^(\d+)\s+OR\s+(MORE|HIGHER|LESS|LOWER)$/.exec(text);
	if (!match) return null;
	const number = Number(match[1]);
	const op = match[2] === 'MORE' || match[2] === 'HIGHER' ? '>=' : '<=';
	return [op, number];
}

function pilotStat(pilot: CatalogPilot, key: string): number {
	if (pilot.stats && key in pilot.stats) return asInt(pilot.stats[key], 0);
	const record = pilot as unknown as Record<string, unknown>;
	return asInt(record[key], 0);
}

interface PilotContext {
	pilot: CatalogPilot;
	otherCards: CatalogUpgrade[];
}

function actionMatches(required: Record<string, unknown>, pilot: CatalogPilot): boolean {
	const reqType = normText(required.type);
	const reqDifficulty = normText(required.difficulty);
	if (!reqType) return true;
	for (const action of pilot.ship_actions ?? []) {
		if (normText(action.type) !== reqType) continue;
		if (reqDifficulty && normText(action.difficulty) !== reqDifficulty) continue;
		return true;
	}
	return false;
}

function restrictionMatches(restriction: Record<string, unknown>, ctx: PilotContext): boolean {
	const pilot = ctx.pilot;

	if ('factions' in restriction) {
		const allowed = new Set(((restriction.factions as string[]) ?? []).map((f) => normalizeFaction(f)));
		if (!allowed.has(normalizeFaction(pilot.faction))) return false;
	}
	if ('ships' in restriction) {
		const allowed = new Set(((restriction.ships as string[]) ?? []).map(normText));
		if (!allowed.has(normText(pilot.ship))) return false;
	}
	if ('sizes' in restriction) {
		const allowed = new Set(((restriction.sizes as string[]) ?? []).map(normText));
		if (!allowed.has(normText(pilot.ship_size))) return false;
	}
	if ('keywords' in restriction) {
		const pilotKeywords = new Set((pilot.keywords ?? []).map(normText));
		const allowed = ((restriction.keywords as string[]) ?? []).map(normText);
		if (!allowed.some((k) => pilotKeywords.has(k))) return false;
	}
	if ('names' in restriction) {
		const allowed = new Set(((restriction.names as string[]) ?? []).map(normName));
		if (!allowed.has(normName(pilot.name))) return false;
	}
	if ('shipAbility' in restriction) {
		const abilityName = normText(pilot.ship_ability?.name);
		const allowed = new Set(((restriction.shipAbility as string[]) ?? []).map(normText));
		if (!allowed.has(abilityName)) return false;
	}
	if ('force_side' in restriction) {
		const sides = new Set(
			(((pilot.force?.side as string[] | undefined) ?? []) as string[]).map(normText),
		);
		const allowed = ((restriction.force_side as string[]) ?? []).map(normText);
		if (!allowed.some((s) => sides.has(s))) return false;
	}
	if ('action' in restriction) {
		const required = restriction.action as Record<string, unknown>;
		if (required && typeof required === 'object' && !actionMatches(required, pilot)) return false;
	}
	if ('arcs' in restriction) {
		const arcs = new Set(
			Object.entries(pilot.arcs ?? {})
				.filter(([, value]) => asInt(value) > 0)
				.map(([key]) => normText(key)),
		);
		const allowed = ((restriction.arcs as string[]) ?? []).map(normText);
		if (!allowed.some((a) => arcs.has(a))) return false;
	}
	if ('shields' in restriction) {
		const shields = pilotStat(pilot, 'shields');
		for (const expr of (restriction.shields as unknown[]) ?? []) {
			const parsed = parseThreshold(expr);
			if (!parsed) continue;
			const [op, number] = parsed;
			if (op === '>=' ? !(shields >= number) : !(shields <= number)) return false;
		}
	}
	if ('initiative' in restriction) {
		const initiative = asInt(pilot.initiative, 0);
		for (const expr of (restriction.initiative as unknown[]) ?? []) {
			const parsed = parseThreshold(expr);
			if (!parsed) continue;
			const [op, number] = parsed;
			if (op === '>=' ? !(initiative >= number) : !(initiative <= number)) return false;
		}
	}
	if ('energy' in restriction) {
		const energy = pilotStat(pilot, 'energy');
		for (const expr of (restriction.energy as unknown[]) ?? []) {
			const parsed = parseThreshold(expr);
			if (!parsed) continue;
			const [op, number] = parsed;
			if (op === '>=' ? !(energy >= number) : !(energy <= number)) return false;
		}
	}
	if ('equipped' in restriction) {
		const wanted = new Set(((restriction.equipped as string[]) ?? []).map(slotLookupKey));
		const matched = ctx.otherCards.some((card) => {
			for (const value of upgradeTypes(card)) if (wanted.has(value)) return true;
			return false;
		});
		if (!matched) return false;
	}
	if ('non-limited' in restriction && restriction['non-limited'] === true) {
		if (asInt(pilot.limited, 0) > 0) return false;
	}
	return true;
}

function upgradeRestrictionsMatch(card: CatalogUpgrade, ctx: PilotContext): boolean {
	for (const restriction of card.restrictions ?? []) {
		if (restriction && typeof restriction === 'object' && !restrictionMatches(restriction, ctx)) {
			return false;
		}
	}
	return true;
}

/** True when a card's per-pilot restrictions allow it on this pilot. */
export function upgradeMatchesPilot(
	card: CatalogUpgrade | null | undefined,
	pilot: CatalogPilot | null | undefined,
	otherCards: CatalogUpgrade[] = [],
): boolean {
	if (!card || !pilot) return false;
	return upgradeRestrictionsMatch(card, { pilot, otherCards });
}

const ACTION_DISPLAY_NAMES: Record<string, string> = {
	lock: 'Target Lock',
	'barrel roll': 'Barrel Roll',
	'rotate arc': 'Rotate Arc',
	slam: 'SLAM',
};

function titleText(value: unknown): string {
	const text = String(value ?? '').trim();
	if (!text) return '';
	return text.replace(/_/g, ' ').replace(/-/g, ' ').trim();
}

function factionDisplay(value: unknown, catalog?: BuildCatalog | null): string {
	const raw = String(value ?? '').trim();
	if (!raw) return '';
	const fromCatalog = (catalog?.factions ?? []).find((f) => f.xws === raw || f.xws === raw.toLowerCase());
	if (fromCatalog?.name) return fromCatalog.name;
	if (KNOWN_FACTIONS.has(normalizeFaction(raw))) {
		const labels: Record<string, string> = {
			rebelalliance: 'Rebel Alliance',
			galacticempire: 'Galactic Empire',
			scumandvillainy: 'Scum and Villainy',
			resistance: 'Resistance',
			firstorder: 'First Order',
			galacticrepublic: 'Galactic Republic',
			separatistalliance: 'Separatist Alliance',
		};
		const label = labels[normalizeFaction(raw)];
		if (label) return label;
	}
	return titleText(raw);
}

function shipDisplay(value: unknown, catalog?: BuildCatalog | null): string {
	const raw = String(value ?? '').trim();
	if (!raw) return '';
	const fromCatalog = catalog?.ships?.[raw] ?? catalog?.ships?.[raw.toLowerCase()];
	if (fromCatalog?.name) return fromCatalog.name;
	return titleText(raw);
}

function actionDisplay(required: unknown): string {
	if (!required || typeof required !== 'object') return '';
	const rec = required as Record<string, unknown>;
	const reqType = String(rec.type ?? '').trim();
	if (!reqType) return '';
	const display = ACTION_DISPLAY_NAMES[reqType.toLowerCase()] ?? reqType;
	const difficulty = String(rec.difficulty ?? '').trim();
	return difficulty
		? `Needs ${display} action (${difficulty})`
		: `Needs ${display} action`;
}

function thresholdDisplay(expr: unknown): string {
	const text = String(expr ?? '').trim();
	const match = /^(\d+)\s+OR\s+(MORE|HIGHER|LESS|LOWER)$/i.exec(text);
	if (match) return `${match[1]} or ${match[2].toLowerCase()}`;
	return text;
}

function restrictionReadableLabels(
	restriction: Record<string, unknown>,
	catalog?: BuildCatalog | null,
): string[] {
	const labels: string[] = [];
	const listValues = (value: unknown): string[] =>
		Array.isArray(value)
			? value.map((v) => String(v ?? '').trim()).filter(Boolean)
			: [];
	for (const [key, value] of Object.entries(restriction ?? {})) {
		if (key === 'factions') {
			const names = listValues(value).map((v) => factionDisplay(v, catalog)).filter(Boolean);
			if (names.length) labels.push(`${names.join(' or ')} faction`);
		} else if (key === 'ships') {
			const names = listValues(value).map((v) => shipDisplay(v, catalog)).filter(Boolean);
			if (names.length) labels.push(`${names.join(' or ')} only`);
		} else if (key === 'sizes') {
			const values = listValues(value);
			if (values.length) labels.push(`${values.join('/')} ship`);
		} else if (key === 'keywords') {
			const values = listValues(value);
			if (values.length) labels.push(`${values.join(' or ')} keyword`);
		} else if (key === 'names') {
			const values = listValues(value);
			if (values.length) labels.push(`${values.join(' or ')} pilot`);
		} else if (key === 'shipAbility') {
			const values = listValues(value);
			if (values.length) labels.push(`Requires ${values.join(' or ')} ship ability`);
		} else if (key === 'force_side') {
			const values = listValues(value);
			if (values.length) {
				labels.push(
					`Requires ${values.map((v) => v.charAt(0).toUpperCase() + v.slice(1).toLowerCase()).join(' or ')} side Force`,
				);
			}
		} else if (key === 'action') {
			const label = actionDisplay(value);
			if (label) labels.push(label);
		} else if (key === 'arcs') {
			const values = listValues(value);
			if (values.length) labels.push(`Requires ${values.join(' or ')}`);
		} else if (key === 'shields' || key === 'initiative' || key === 'energy') {
			const values = (Array.isArray(value) ? value : [])
				.map((v) => thresholdDisplay(v))
				.filter(Boolean);
			if (values.length) {
				const prefix = key.charAt(0).toUpperCase() + key.slice(1);
				labels.push(`${prefix} ${values.join(' or ')}`);
			}
		} else if (key === 'equipped') {
			const values = listValues(value);
			if (values.length) labels.push(`Requires ${values.join(' or ')} equipped`);
		} else if (key === 'solitary') {
			if (value === true) labels.push('Solitary');
		} else if (key === 'standardized') {
			if (value === true) labels.push('Standardized');
		} else if (key === 'non-limited') {
			if (value === true) labels.push('Non-limited ship');
		} else if (Array.isArray(value)) {
			labels.push(`${key}: ${value.map(String).join(' or ')}`);
		} else if (value && typeof value === 'object') {
			const details = Object.entries(value as Record<string, unknown>)
				.map(([k, v]) => `${k}=${String(v)}`)
				.join(', ');
			labels.push(details ? `${key}: ${details}` : key);
		} else if (value !== null && value !== undefined && value !== false) {
			labels.push(`${key}: ${String(value)}`);
		}
	}
	return labels;
}

/** Readable requirement labels for an upgrade card (mirrors backend catalog). */
export function upgradeRequirements(
	card: CatalogUpgrade | null | undefined,
	catalog?: BuildCatalog | null,
): string[] {
	if (!card) return [];
	if (Array.isArray(card.requirements) && card.requirements.length) {
		return [...card.requirements];
	}
	if (Array.isArray(card.requirements) && !(card.restrictions ?? []).length) {
		return [];
	}
	const labels: string[] = [];
	const seen = new Set<string>();
	for (const restriction of card.restrictions ?? []) {
		if (!restriction || typeof restriction !== 'object') continue;
		for (const label of restrictionReadableLabels(restriction, catalog)) {
			if (label && !seen.has(label)) {
				seen.add(label);
				labels.push(label);
			}
		}
	}
	return labels;
}

/** Requirement labels for the restrictions that fail on this pilot/ship. */
export function upgradeRequirementFailures(
	card: CatalogUpgrade | null | undefined,
	pilot: CatalogPilot | null | undefined,
	otherCards: CatalogUpgrade[] = [],
	catalog?: BuildCatalog | null,
): string[] {
	if (!card || !pilot) return [];
	const ctx: PilotContext = { pilot, otherCards };
	const failures: string[] = [];
	const seen = new Set<string>();
	for (const restriction of card.restrictions ?? []) {
		if (!restriction || typeof restriction !== 'object') continue;
		if (restrictionMatches(restriction, ctx)) continue;
		const labels = restrictionReadableLabels(restriction, catalog);
		if (!labels.length) labels.push(JSON.stringify(restriction));
		for (const label of labels) {
			if (label && !seen.has(label)) {
				seen.add(label);
				failures.push(label);
			}
		}
	}
	return failures;
}

function hasStandardizedRestriction(card: CatalogUpgrade): boolean {
	return (card.restrictions ?? []).some((r) => r && r.standardized === true);
}

function isSolitaryCard(card: CatalogUpgrade): boolean {
	return (card.restrictions ?? []).some((r) => r && r.solitary === true);
}

function standardizedShipAbilities(card: CatalogUpgrade): Set<string> | null {
	let found = false;
	const values = new Set<string>();
	for (const restriction of card.restrictions ?? []) {
		if (restriction && 'shipAbility' in restriction) {
			found = true;
			for (const ability of (restriction.shipAbility as string[]) ?? []) {
				values.add(normText(ability));
			}
		}
	}
	return found ? values : null;
}

/** Flatten dict/list XWS upgrades into ordered (slot_key, upgrade_id) pairs. */
export function flattenPilotUpgrades(raw: unknown): Array<[string, string]> {
	const out: Array<[string, string]> = [];
	if (Array.isArray(raw)) {
		for (const item of raw) {
			if (item && typeof item === 'object') {
				const rec = item as Record<string, unknown>;
				const uid = rec.xws ?? rec.id ?? rec.name;
				if (uid) out.push(['', String(uid)]);
			} else if (item) {
				out.push(['', String(item)]);
			}
		}
		return out;
	}
	if (raw && typeof raw === 'object') {
		for (const [slot, items] of Object.entries(raw as Record<string, unknown>)) {
			if (Array.isArray(items)) {
				for (const item of items) {
					if (item && typeof item === 'object') {
						const rec = item as Record<string, unknown>;
						const uid = rec.xws ?? rec.id ?? rec.name;
						if (uid) out.push([String(slot), String(uid)]);
					} else if (item) {
						out.push([String(slot), String(item)]);
					}
				}
			} else if (items && typeof items === 'object') {
				const rec = items as Record<string, unknown>;
				const uid = rec.xws ?? rec.id ?? rec.name;
				if (uid) out.push([String(slot), String(uid)]);
			} else if (items) {
				out.push([String(slot), String(items)]);
			}
		}
	}
	return out;
}

export function slotXwsKeyForUpgrade(card: CatalogUpgrade | null | undefined, fallbackKey = ''): string {
	const options = upgradeSlotOptions(card);
	if (options.length && options[0].length) return slotXwsKey(options[0][0]);
	if (fallbackKey) return slotXwsKey(fallbackKey);
	if (card?.type) return slotXwsKey(card.type);
	return 'unknown';
}

export function slotOptionsFit(required: string[], available: Map<string, number>): boolean {
	const need = new Map<string, number>();
	for (const slot of required) need.set(slot, (need.get(slot) ?? 0) + 1);
	for (const [slot, count] of need) {
		if ((available.get(slot) ?? 0) < count) return false;
	}
	return true;
}

function allocateSlots(requirements: string[][][], available: Map<string, number>): boolean {
	if (!requirements.length) return true;
	const ordered = [...requirements].sort((a, b) => {
		const maxA = Math.max(0, ...a.map((o) => o.length));
		const maxB = Math.max(0, ...b.map((o) => o.length));
		return a.length - b.length || maxB - maxA;
	});
	function backtrack(index: number, remaining: Map<string, number>): boolean {
		if (index >= ordered.length) return true;
		for (const option of ordered[index]) {
			const need = new Map<string, number>();
			for (const slot of option) need.set(slot, (need.get(slot) ?? 0) + 1);
			let fits = true;
			for (const [slot, count] of need) {
				if ((remaining.get(slot) ?? 0) < count) fits = false;
			}
			if (!fits) continue;
			for (const [slot, count] of need) remaining.set(slot, (remaining.get(slot) ?? 0) - count);
			if (backtrack(index + 1, remaining)) return true;
			for (const [slot, count] of need) remaining.set(slot, (remaining.get(slot) ?? 0) + count);
		}
		return false;
	}
	return backtrack(0, new Map(available));
}

export function pilotBaseSlots(pilot: CatalogPilot | null | undefined): string[] {
	return (pilot?.slots ?? []).map((s) => canonicalSlot(s)).filter(Boolean);
}

export interface PilotWildcardSpec {
	slot: string;
	allowed: Set<string>;
}

/** Synthetic weapon wildcard slots granted by ship abilities (mirrors backend). */
export function pilotWildcardSpecs(pilot: CatalogPilot | null | undefined): PilotWildcardSpec[] {
	if (!pilot) return [];
	const ability = pilot.ship_ability;
	const name = normText(typeof ability === 'object' && ability ? ability.name : ability);
	const text = normText(typeof ability === 'object' && ability ? ability.text : '');
	const specs: PilotWildcardSpec[] = [];
	if (name.includes('weapon hardpoint') || text.includes('weapon hardpoint')) {
		specs.push({
			slot: WILDCARD_HARDPOINT_SLOT,
			allowed: new Set(['Cannon', 'Torpedo', 'Missile']),
		});
	}
	if (name.includes('versatile frame') || text.includes('versatile frame')) {
		specs.push({
			slot: WILDCARD_VERSATILE_SLOT,
			allowed: new Set(['Torpedo', 'Missile']),
		});
	}
	return specs;
}

/** Printed slots + Force capacity (max(printed, force.value)) + ship-ability wildcards. */
export function pilotAvailableSlots(pilot: CatalogPilot | null | undefined): Map<string, number> {
	const available = new Map<string, number>();
	for (const slot of pilotBaseSlots(pilot)) {
		available.set(slot, (available.get(slot) ?? 0) + 1);
	}
	const forceValue = asInt(pilot?.force, 0);
	const printedForce = available.get('Force Power') ?? 0;
	if (forceValue > printedForce) available.set('Force Power', forceValue);
	for (const spec of pilotWildcardSpecs(pilot)) {
		available.set(spec.slot, (available.get(spec.slot) ?? 0) + 1);
	}
	return available;
}

export function pilotEffectiveSlots(
	pilot: CatalogPilot,
	cards: CatalogUpgrade[],
): Map<string, number> {
	const available = pilotAvailableSlots(pilot);
	for (const card of cards) {
		for (const [slot, amount] of upgradeSlotGrants(card)) {
			available.set(slot, (available.get(slot) ?? 0) + amount);
		}
	}
	return available;
}

/** Upgrade slot options expanded with the pilot's synthetic weapon wildcards. */
export function upgradeSlotOptionsForPilot(
	card: CatalogUpgrade | null | undefined,
	pilot: CatalogPilot | null | undefined,
): string[][] {
	const options = upgradeSlotOptions(card);
	const specs = pilotWildcardSpecs(pilot);
	if (!specs.length) return options;
	const expanded: string[][] = [];
	const seen = new Set<string>();
	const add = (option: string[]) => {
		const key = [...option].sort().join('|');
		if (seen.has(key)) return;
		seen.add(key);
		expanded.push(option);
	};
	for (const option of options) {
		add([...option]);
		for (const spec of specs) {
			for (let index = 0; index < option.length; index++) {
				if (!spec.allowed.has(canonicalSlot(option[index]))) continue;
				const replacement = [...option];
				replacement[index] = spec.slot;
				add(replacement);
			}
		}
	}
	return expanded;
}

export interface PilotSlotEntry {
	uid: string;
	slotKey: string;
	itemIndex: number;
	card: CatalogUpgrade;
}

export interface PilotSlotTile {
	key: string;
	slot: string;
	card?: CatalogUpgrade;
	entry?: PilotSlotEntry;
	requiredSlots?: string[];
}

function countSlots(slots: string[]): Map<string, number> {
	const counts = new Map<string, number>();
	for (const slot of slots) counts.set(slot, (counts.get(slot) ?? 0) + 1);
	return counts;
}

/**
 * Build the visual card/slot tiles for a pilot: equipped upgrades each consume
 * one or more slot capacities (multi-slot cards included), and remaining slot
 * capacity becomes empty selectable tiles in the pilot's printed slot order.
 */
export function pilotSlotTiles(
	pilotCard: CatalogPilot | null | undefined,
	entries: PilotSlotEntry[],
): PilotSlotTile[] {
	if (!pilotCard || pilotCard.is_standard_loadout) return [];

	const slotPool = pilotBaseSlots(pilotCard);
	const forceValue = asInt(pilotCard.force, 0);
	const printedForce = slotPool.filter((slot) => slot === 'Force Power').length;
	for (let i = printedForce; i < forceValue; i++) slotPool.push('Force Power');
	for (const spec of pilotWildcardSpecs(pilotCard)) slotPool.push(spec.slot);
	for (const entry of entries) {
		for (const [slot, amount] of upgradeSlotGrants(entry.card)) {
			if (amount > 0) {
				for (let i = 0; i < amount; i++) slotPool.push(slot);
			} else if (amount < 0) {
				for (let i = 0; i < -amount; i++) {
					const idx = slotPool.lastIndexOf(slot);
					if (idx !== -1) slotPool.splice(idx, 1);
				}
			}
		}
	}

	const entryOptions = entries.map((entry) => {
		const options = upgradeSlotOptionsForPilot(entry.card, pilotCard);
		return options.length ? options : [[]];
	});
	const order = entries
		.map((_, index) => index)
		.sort((a, b) => {
			const maxA = Math.max(0, ...entryOptions[a].map((option) => option.length));
			const maxB = Math.max(0, ...entryOptions[b].map((option) => option.length));
			return maxB - maxA || a - b;
		});
	const remaining = countSlots(slotPool);
	const chosen: string[][] = new Array(entries.length);

	function assign(position: number): boolean {
		if (position >= order.length) return true;
		const entryIndex = order[position];
		for (const option of entryOptions[entryIndex]) {
			const need = countSlots(option);
			let fits = true;
			for (const [slot, count] of need) {
				if ((remaining.get(slot) ?? 0) < count) {
					fits = false;
					break;
				}
			}
			if (!fits) continue;
			for (const [slot, count] of need) remaining.set(slot, (remaining.get(slot) ?? 0) - count);
			chosen[entryIndex] = option;
			if (assign(position + 1)) return true;
			for (const [slot, count] of need) remaining.set(slot, (remaining.get(slot) ?? 0) + count);
		}
		return false;
	}

	if (!assign(0)) {
		entries.forEach((_, index) => {
			chosen[index] = entryOptions[index][0] ?? [];
		});
	}

	const used = new Array(slotPool.length).fill(false);
	const placed = new Array(entries.length).fill(false);
	const tiles: PilotSlotTile[] = [];

	for (let pos = 0; pos < slotPool.length; pos++) {
		if (used[pos]) continue;
		const slot = slotPool[pos];
		const candidates = entries
			.map((_, index) => index)
			.filter((index) => !placed[index] && (chosen[index] ?? []).includes(slot));
		if (candidates.length) {
			candidates.sort((a, b) => {
				const score = (index: number) => {
					const option = chosen[index] ?? [];
					if (canonicalSlot(entries[index].slotKey) === slot) return 0;
					if (option[0] === slot) return 1;
					return 2;
				};
				return score(a) - score(b) || a - b;
			});
			const entryIndex = candidates[0];
			const need = [...(chosen[entryIndex] ?? [slot])];
			used[pos] = true;
			const remainingNeed = [...need];
			const removeIndex = remainingNeed.indexOf(slot);
			if (removeIndex !== -1) remainingNeed.splice(removeIndex, 1);
			for (const requiredSlot of remainingNeed) {
				const found = slotPool.findIndex(
					(candidateSlot, idx) => !used[idx] && candidateSlot === requiredSlot,
				);
				if (found !== -1) used[found] = true;
			}
			placed[entryIndex] = true;
			const entry = entries[entryIndex];
			tiles.push({
				key: `u:${entryIndex}:${entry.uid}:${entry.itemIndex}`,
				slot,
				card: entry.card,
				entry,
				requiredSlots: need,
			});
		} else {
			used[pos] = true;
			tiles.push({ key: `s:${pos}:${slot}`, slot });
		}
	}

	entries.forEach((entry, index) => {
		if (placed[index]) return;
		const option = chosen[index] ?? [];
		tiles.push({
			key: `u:${index}:${entry.uid}:${entry.itemIndex}`,
			slot: option[0] || entry.card.type || 'Upgrade',
			card: entry.card,
			entry,
			requiredSlots: option,
		});
	});

	return tiles;
}

export interface NameCountEntry {
	name: string;
	count: number;
	limitedCap: number | null;
	restrictedCap: number | null;
	limited: boolean;
	restricted: boolean;
}

export function squadNameCounts(catalog: BuildCatalog, squad: SquadDocument): Map<string, NameCountEntry> {
	const groups = new Map<string, Array<{ name: string; limited: number; restricted: number }>>();
	function add(name: string, limited: number, restricted: number) {
		const key = normName(name);
		if (!key) return;
		const list = groups.get(key) ?? [];
		list.push({ name, limited, restricted });
		groups.set(key, list);
	}
	for (const rawPilot of squad.pilots ?? []) {
		const pilotCard = catalog.pilots[rawPilot.id];
		if (!pilotCard) continue;
		add(pilotCard.name || rawPilot.id, asInt(pilotCard.limited), asInt(pilotCard.restricted));
		const fixed = pilotCard.is_standard_loadout ? pilotCard.standard_loadout ?? [] : [];
		for (const uid of fixed) {
			const card = catalog.upgrades[uid];
			if (card) add(card.name || uid, asInt(card.limited), asInt(card.restricted));
		}
		const fixedSet = new Set(fixed);
		for (const [, uid] of flattenPilotUpgrades(rawPilot.upgrades)) {
			if (fixedSet.has(uid)) continue;
			const card = catalog.upgrades[uid];
			if (card) add(card.name || uid, asInt(card.limited), asInt(card.restricted));
		}
	}
	const result = new Map<string, NameCountEntry>();
	for (const [key, entries] of groups) {
		const limitedCaps = entries.map((e) => e.limited).filter((n) => n > 0);
		const restrictedCaps = entries.map((e) => e.restricted).filter((n) => n > 0);
		result.set(key, {
			name: entries[0].name,
			count: entries.length,
			limitedCap: limitedCaps.length ? Math.min(...limitedCaps) : null,
			restrictedCap: restrictedCaps.length ? Math.min(...restrictedCaps) : null,
			limited: limitedCaps.length > 0,
			restricted: restrictedCaps.length > 0,
		});
	}
	return result;
}

export function validateSquad(squad: SquadDocument, catalog: BuildCatalog): ValidationResult {
	const rules = catalog.rules ?? ({} as BuildCatalog['rules']);
	const budget = asInt(rules.points_budget, FALLBACK_BUDGET);
	const minPoints = asInt(rules.min_points, FALLBACK_MIN_POINTS);
	const minShips = asInt(rules.min_ships, FALLBACK_MIN_SHIPS);
	const maxShips = asInt(rules.max_ships, FALLBACK_MAX_SHIPS);

	const pilotsCatalog = catalog.pilots ?? {};
	const upgradesCatalog = catalog.upgrades ?? {};
	const rawPilots = Array.isArray(squad.pilots) ? squad.pilots : [];

	const factionRaw = squad.faction ?? '';
	const faction = normalizeFaction(factionRaw);
	const factionValid = isKnownFaction(factionRaw);

	const errors: ValidationIssue[] = [];
	const warnings: ValidationIssue[] = [];
	const pilotResults: PilotValidationResult[] = [];
	const limitEntries: Array<{
		nameKey: string;
		name: string;
		limited: number;
		restricted: number;
		pilotIndex: number;
		cardId: string;
		isPilot: boolean;
		card: CatalogPilot | CatalogUpgrade;
	}> = [];
	const internal = new Map<
		number,
		{
			pilotCard: CatalogPilot;
			isStandardLoadout: boolean;
			selectedIds: Set<string>;
			standardizedCards: Array<[string, CatalogUpgrade]>;
		}
	>();

	function addError(
		code: string,
		message: string,
		path = '',
		pilotIndex: number | null = null,
		cardId: string | null = null,
		requirements: string[] | null = null,
	) {
		const issue = makeIssue(code, message, path, pilotIndex, cardId, requirements);
		errors.push(issue);
		if (pilotIndex !== null && pilotIndex >= 0 && pilotIndex < pilotResults.length) {
			pilotResults[pilotIndex].errors.push(issue);
		}
	}

	let totalPoints = 0;

	rawPilots.forEach((rawPilot, index) => {
		const pilotId = String(rawPilot?.id ?? '');
		const requestedShip = String(rawPilot?.ship ?? '');
		const pilotCard = pilotsCatalog[pilotId];
		const isStandardLoadout = Boolean(pilotCard?.is_standard_loadout);

		const pilotResult: PilotValidationResult = {
			index,
			pilot_id: pilotId,
			name: pilotCard?.name ?? pilotId,
			ship: pilotCard?.ship ?? requestedShip,
			faction: pilotCard?.faction ?? '',
			points: 0,
			loadout_cap: 0,
			loadout_spent: 0,
			loadout_remaining: 0,
			slots: [...(pilotCard?.slots ?? [])],
			upgrades: [],
			errors: [],
			warnings: [],
		};
		pilotResults.push(pilotResult);
		const basePath = `pilots[${index}]`;

		if (!pilotCard) {
			addError('unknown_pilot', `Unknown pilot: ${pilotId || '(empty)'}`, `${basePath}.id`, index, pilotId || null);
			return;
		}

		const pilotPoints = asInt(pilotCard.cost, 0);
		totalPoints += pilotPoints;
		pilotResult.points = pilotPoints;
		pilotResult.loadout_cap = asInt(pilotCard.loadout, 0);

		if (!pilotCard.standard) {
			addError('not_standard', `${pilotCard.name || pilotId} is not legal in Standard.`, `${basePath}.id`, index, pilotId);
		}

		if (factionValid) {
			if (normalizeFaction(pilotCard.faction) !== faction) {
				addError(
					'faction_mismatch',
					`${pilotCard.name || pilotId} is ${normalizeFaction(pilotCard.faction)}, not ${faction}.`,
					`${basePath}.faction`,
					index,
					pilotId,
				);
			}
		} else if (!factionRaw) {
			addError('faction_required', 'Select a faction for the squad.', 'faction', index);
		}

		if (requestedShip && requestedShip !== pilotCard.ship) {
			addError(
				'ship_mismatch',
				`${pilotCard.name || pilotId} flies ${pilotCard.ship}, not ${requestedShip}.`,
				`${basePath}.ship`,
				index,
				pilotId,
			);
		}

		limitEntries.push({
			nameKey: normName(pilotCard.name || pilotId),
			name: pilotCard.name || pilotId,
			limited: asInt(pilotCard.limited),
			restricted: asInt(pilotCard.restricted),
			pilotIndex: index,
			cardId: pilotId,
			isPilot: true,
			card: pilotCard,
		});

		const rawPairs = flattenPilotUpgrades(rawPilot.upgrades);
		const fixedIds = isStandardLoadout ? [...(pilotCard.standard_loadout ?? [])] : [];
		const fixedSet = new Set(fixedIds);
		const upgradeEntries: Array<[string, string, CatalogUpgrade | null]> = [];
		for (const [slotKey, uid] of rawPairs) {
			if (isStandardLoadout && fixedSet.has(uid)) continue;
			upgradeEntries.push([slotKey, uid, upgradesCatalog[uid] ?? null]);
		}

		const fixedCards: CatalogUpgrade[] = [];
		for (const uid of fixedIds) {
			const card = upgradesCatalog[uid];
			if (!card) continue;
			fixedCards.push(card);
			pilotResult.upgrades.push({
				id: uid,
				slot: slotXwsKeyForUpgrade(card),
				name: card.name || uid,
				type: card.type ?? '',
				cost: 0,
				fixed: true,
				image: card.image ?? '',
				limited: asInt(card.limited),
				restricted: asInt(card.restricted),
			});
			limitEntries.push({
				nameKey: normName(card.name || uid),
				name: card.name || uid,
				limited: asInt(card.limited),
				restricted: asInt(card.restricted),
				pilotIndex: index,
				cardId: uid,
				isPilot: false,
				card,
			});
		}

		const selectedCards: CatalogUpgrade[] = [];
		const selectedIds: string[] = [];
		const selectedWithSlot: Array<[CatalogUpgrade, string, string]> = [];
		let loadoutSpent = 0;

		upgradeEntries.forEach(([slotKey, uid, card], upIndex) => {
			const upPath = `${basePath}.upgrades[${upIndex}]`;
			if (!card) {
				addError('unknown_upgrade', `Unknown upgrade: ${uid}`, upPath, index, uid);
				return;
			}
			if (!card.standard) {
				addError('not_standard', `${card.name || uid} is not legal in Standard.`, upPath, index, uid);
			}
			if (card.standard_loadout_only) {
				addError(
					'standard_loadout_only',
					`${card.name || uid} is only available as part of a Standard Loadout.`,
					upPath,
					index,
					uid,
				);
			}
			if (isStandardLoadout) {
				addError('standard_loadout', 'Standard Loadout pilots cannot equip additional upgrades.', upPath, index, uid);
				return;
			}
			const cost = asInt(card.cost, 0);
			loadoutSpent += cost;
			selectedCards.push(card);
			selectedIds.push(uid);
			selectedWithSlot.push([card, uid, slotKey]);
			pilotResult.upgrades.push({
				id: uid,
				slot: slotXwsKeyForUpgrade(card, slotKey),
				name: card.name || uid,
				type: card.type ?? '',
				cost,
				fixed: false,
				image: card.image ?? '',
				limited: asInt(card.limited),
				restricted: asInt(card.restricted),
			});
			limitEntries.push({
				nameKey: normName(card.name || uid),
				name: card.name || uid,
				limited: asInt(card.limited),
				restricted: asInt(card.restricted),
				pilotIndex: index,
				cardId: uid,
				isPilot: false,
				card,
			});
		});

		const nameCounts = new Map<string, number>();
		for (const card of [...fixedCards, ...selectedCards]) {
			const key = normName(card.name);
			nameCounts.set(key, (nameCounts.get(key) ?? 0) + 1);
		}
		for (const [key, count] of nameCounts) {
			if (count > 1) {
				const cardName =
					[...fixedCards, ...selectedCards].find((c) => normName(c.name) === key)?.name ?? key;
				addError(
					'duplicate_upgrade',
					`A ship cannot equip more than one copy of ${cardName}.`,
					`${basePath}.upgrades`,
					index,
				);
			}
		}

		if (!isStandardLoadout) {
			const available = pilotEffectiveSlots(pilotCard, selectedCards);
			const negative = [...available.entries()].filter(([, count]) => count < 0).map(([slot]) => slot);
			if (negative.length) {
				addError(
					'slot_capacity',
					`Upgrade slot grants leave negative slots on ${pilotCard.name || pilotId}: ${negative.sort().join(', ')}.`,
					`${basePath}.upgrades`,
					index,
				);
				for (const slot of negative) available.set(slot, 0);
			}

			const optionLists: string[][][] = [];
			let anyIndividualFailure = false;
			for (const card of selectedCards) {
				const options = upgradeSlotOptionsForPilot(card, pilotCard);
				if (!options.length) continue;
				optionLists.push(options);
				if (!options.some((option) => slotOptionsFit(option, available))) {
					anyIndividualFailure = true;
					const required = options.reduce((a, b) => (b.length < a.length ? b : a));
					addError(
						'slot_requirement',
						`${card.name || card.xws} requires ${required.join(' + ')} slot(s).`,
						`${basePath}.upgrades`,
						index,
						card.xws || card.id,
					);
				}
			}
			if (optionLists.length && !anyIndividualFailure && !allocateSlots(optionLists, available)) {
				addError(
					'slot_allocation',
					`Equipped upgrades on ${pilotCard.name || pilotId} require overlapping slots.`,
					`${basePath}.upgrades`,
					index,
				);
			}

			selectedWithSlot.forEach(([card, uid], selIndex) => {
				const otherCards = fixedCards.concat(selectedCards.filter((_, k) => k !== selIndex));
				if (!upgradeRestrictionsMatch(card, { pilot: pilotCard, otherCards })) {
					const failures = upgradeRequirementFailures(card, pilotCard, otherCards, catalog);
					const detail = failures.join(', ');
					addError(
						'upgrade_restriction',
						`${card.name || uid} cannot be equipped on ${pilotCard.name || pilotId}${detail ? ` (${detail})` : ''}.`,
						`${basePath}.upgrades[${selIndex}]`,
						index,
						uid,
						failures,
					);
				}
			});
		}

		pilotResult.loadout_spent = loadoutSpent;
		pilotResult.loadout_remaining = pilotResult.loadout_cap - loadoutSpent;
		if (!isStandardLoadout && loadoutSpent > pilotResult.loadout_cap) {
			addError(
				'loadout_exceeded',
				`${pilotCard.name || pilotId} spends ${loadoutSpent} loadout (cap ${pilotResult.loadout_cap}).`,
				`${basePath}.loadout`,
				index,
				pilotId,
			);
		}

		// Internal metadata for cross-pilot rules below.
		internal.set(index, {
			pilotCard,
			isStandardLoadout,
			selectedIds: new Set(selectedIds),
			standardizedCards: selectedWithSlot
				.filter(([card]) => hasStandardizedRestriction(card))
				.map(([card, uid]) => [uid, card] as [string, CatalogUpgrade]),
		});
	});

	// Faction presence.
	if (rawPilots.length && !factionValid && factionRaw) {
		addError('faction_invalid', `Unknown faction: ${factionRaw}`, 'faction');
	}

	// Limited / Restricted caps by card name.
	const grouped = new Map<string, typeof limitEntries>();
	for (const entry of limitEntries) {
		const list = grouped.get(entry.nameKey) ?? [];
		list.push(entry);
		grouped.set(entry.nameKey, list);
	}
	for (const group of grouped.values()) {
		const displayName = group[0].name;
		const limitedCaps = group.map((e) => e.limited).filter((n) => n > 0);
		if (limitedCaps.length) {
			const cap = Math.min(...limitedCaps);
			if (group.length > cap) {
				const excess = group[cap];
				addError(
					'limited',
					`Limited ${cap}: ${displayName} can be included at most ${cap} time(s) in a squad (${group.length} included).`,
					'squad',
					excess.pilotIndex,
					excess.cardId,
				);
			}
		}
		const restrictedCaps = group.map((e) => e.restricted).filter((n) => n > 0);
		if (restrictedCaps.length) {
			const cap = Math.min(...restrictedCaps);
			if (group.length > cap) {
				const excess = group[cap];
				addError(
					'restricted',
					`Restricted ${cap}: ${displayName} can be included at most ${cap} time(s) in a squad (${group.length} included).`,
					'squad',
					excess.pilotIndex,
					excess.cardId,
				);
			}
		}
	}

	// Solitary.
	const solitaryByType = new Map<string, typeof limitEntries>();
	for (const entry of limitEntries) {
		if (entry.isPilot) continue;
		const card = entry.card as CatalogUpgrade;
		if (!isSolitaryCard(card)) continue;
		const type = slotLookupKey(card.type || card.slots?.[0] || '');
		const list = solitaryByType.get(type) ?? [];
		list.push(entry);
		solitaryByType.set(type, list);
	}
	for (const [, entries] of solitaryByType) {
		if (entries.length > 1) {
			const excess = entries[1];
			const label = (entries[0].card as CatalogUpgrade).type || 'upgrade';
			addError(
				'solitary',
				`Solitary: a squad can include only one ${label} upgrade with the Solitary restriction.`,
				'squad',
				excess.pilotIndex,
				excess.cardId,
			);
		}
	}

	// Standardized.
	for (const [i, info] of internal) {
		if (info.isStandardLoadout) continue;
		for (const [uid, stdCard] of info.standardizedCards) {
			const requiredAbilities = standardizedShipAbilities(stdCard);
			for (const [j, other] of internal) {
				if (i === j || other.isStandardLoadout) continue;
				if (other.pilotCard.ship !== info.pilotCard.ship) continue;
				if (requiredAbilities) {
					const otherAbility = normText(other.pilotCard.ship_ability?.name);
					if (!requiredAbilities.has(otherAbility)) continue;
				}
				if (!other.selectedIds.has(uid)) {
					addError(
						'standardized',
						`Standardized: ${other.pilotCard.name || other.pilotCard.id} (${other.pilotCard.ship}) must also equip ${stdCard.name || uid}.`,
						`pilots[${j}].upgrades`,
						j,
						uid,
					);
				}
			}
		}
	}

	const shipCount = rawPilots.length;

	// Standard obstacle selection: exactly three unique obstacles from the
	// official non-Epic pool.
	const obstaclesRequired = asInt(rules.obstacles_required, 3);
	const obstaclesCatalog = new Map<string, { name: string; standard: boolean }>();
	for (const entry of catalog.obstacles ?? []) {
		if (entry?.id) {
			obstaclesCatalog.set(entry.id, {
				name: entry.name || entry.id,
				standard: entry.standard !== false,
			});
		}
	}
	const rawObstacles = Array.isArray(squad.obstacles) ? squad.obstacles : [];
	const obstacleIds = rawObstacles.map((value) => String(value ?? '').trim());
	if (obstacleIds.length !== obstaclesRequired) {
		addError(
			'obstacles_count',
			`Select exactly ${obstaclesRequired} unique obstacles for Standard play (${obstacleIds.length} selected).`,
			'obstacles',
		);
	}
	const seenObstacles = new Set<string>();
	obstacleIds.forEach((obstacleId, obstacleIndex) => {
		const obstaclePath = `obstacles[${obstacleIndex}]`;
		if (!obstacleId) {
			addError('unknown_obstacle', 'Obstacle selection contains an empty id.', obstaclePath);
			return;
		}
		const obstacleCard = obstaclesCatalog.get(obstacleId);
		if (!obstacleCard) {
			addError('unknown_obstacle', `Unknown obstacle: ${obstacleId}`, obstaclePath, null, obstacleId);
			return;
		}
		if (!obstacleCard.standard) {
			addError(
				'obstacle_not_standard',
				`${obstacleCard.name} is not legal in Standard.`,
				obstaclePath,
				null,
				obstacleId,
			);
		}
		const key = obstacleId.toLowerCase();
		if (seenObstacles.has(key)) {
			addError(
				'duplicate_obstacle',
				`A player may not select two of the same obstacle: ${obstacleCard.name}.`,
				obstaclePath,
				null,
				obstacleId,
			);
		} else {
			seenObstacles.add(key);
		}
	});

	if (shipCount > maxShips) {
		addError('max_ships', `Squads can include at most ${maxShips} ships (${shipCount} included).`, 'squad');
	}
	if (shipCount < minShips) {
		addError('min_ships', `Squads must include at least ${minShips} ships (${shipCount} included).`, 'squad');
	}
	if (totalPoints > budget) {
		addError('over_budget', `Squad is ${totalPoints} points; the maximum is ${budget}.`, 'squad');
	}
	if (totalPoints < minPoints) {
		addError('min_points', `Squad is ${totalPoints} points; Standard squads must be worth at least ${minPoints} points.`, 'squad');
	}

	return {
		legal: errors.length === 0,
		format: FORMAT_ID,
		points: totalPoints,
		budget,
		min_points: minPoints,
		remaining_points: budget - totalPoints,
		ship_count: shipCount,
		min_ships: minShips,
		max_ships: maxShips,
		pilots: pilotResults,
		errors,
		warnings,
	};
}
