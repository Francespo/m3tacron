/**
 * Squad document codec (mirrors backend/build/codec.py).
 * Tolerant XWS import, plain XWS export, readable text, and /build?d= links.
 */
import type { BuildCatalog, CatalogPilot, CatalogUpgrade, SquadDocument, SquadPilot, ValidationResult } from './types';
import { BUILD_FORMAT_STANDARD_XWA, SQUAD_SCHEMA } from './types';
import {
	canonicalSlot,
	slotXwsKey,
} from './slots';
import {
	flattenPilotUpgrades,
	normalizeFaction,
	slotXwsKeyForUpgrade,
	upgradeSlotOptions,
	validateSquad,
} from './rules';

export class BuildCodecError extends Error {}

const PACK_SUFFIXES = [
	'-armedanddangerous',
	'-evacuationofdqar',
	'-battleoverendor',
	'-battleofyavin',
	'-siegeofcoruscant',
	'-alphastrike',
	'-lsl',
];

function stripPackSuffix(value: string): string {
	for (const suffix of PACK_SUFFIXES) {
		if (value.endsWith(suffix)) return value.slice(0, -suffix.length);
	}
	return value;
}

function resolvePilotId(rawId: string, catalog: BuildCatalog): string {
	const pilots = catalog.pilots ?? {};
	if (rawId in pilots) return rawId;
	const lower = rawId.toLowerCase();
	if (lower in pilots) return lower;
	const clean = stripPackSuffix(lower);
	if (clean in pilots) return clean;
	return rawId;
}

function resolveShip(rawShip: string, pilotCard: CatalogPilot | undefined, catalog: BuildCatalog): string {
	const ships = catalog.ships ?? {};
	if (rawShip) {
		const candidate = rawShip.trim().toLowerCase();
		if (candidate in ships) return candidate;
		const clean = stripPackSuffix(candidate);
		if (clean in ships) return clean;
	}
	if (pilotCard?.ship) return pilotCard.ship;
	return rawShip.trim().toLowerCase();
}

function resolveUpgradeId(rawId: string, catalog: BuildCatalog): string {
	const upgrades = catalog.upgrades ?? {};
	const candidate = rawId.trim();
	if (candidate in upgrades) return candidate;
	const lower = candidate.toLowerCase();
	if (lower in upgrades) return lower;
	const clean = stripPackSuffix(lower);
	if (clean in upgrades) return clean;
	const canonical = canonicalUpgradeAlias(clean);
	if (canonical in upgrades) return canonical;
	const canonicalRaw = canonicalUpgradeAlias(candidate);
	if (canonicalRaw in upgrades) return canonicalRaw;
	return canonicalRaw;
}

function canonicalUpgradeAlias(xws: string): string {
	// XWA stores the Gar Saxon crew card as garsaxon-crew (bare garsaxon is
	// the pilot), while builders still emit the bare id.
	if (xws === 'garsaxon') return 'garsaxon-crew';
	return xws;
}

function fallbackSlotKey(card: CatalogUpgrade | undefined, rawSlot = ''): string {
	if (card) {
		const options = upgradeSlotOptions(card);
		if (options.length && options[0].length) return slotXwsKey(options[0][0]);
		if (card.type) return slotXwsKey(card.type);
	}
	if (rawSlot) return slotXwsKey(rawSlot);
	return 'unknown';
}

function normalizeUpgradesForPilot(
	rawUpgrades: unknown,
	pilotCard: CatalogPilot | undefined,
	catalog: BuildCatalog,
): Record<string, string[]> {
	const upgradesCatalog = catalog.upgrades ?? {};
	const fixedSet = new Set(
		pilotCard?.is_standard_loadout ? pilotCard.standard_loadout ?? [] : [],
	);
	const grouped: Record<string, string[]> = {};
	for (const [rawSlot, rawUid] of flattenPilotUpgrades(rawUpgrades)) {
		const uid = resolveUpgradeId(String(rawUid), catalog);
		if (fixedSet.has(uid)) continue;
		const card = upgradesCatalog[uid];
		const originalKey = rawSlot ? slotXwsKey(rawSlot) : '';
		let slotKey = '';
		if (originalKey && originalKey !== 'unknown') {
			if (card) {
				const optionSlots = new Set<string>();
				for (const option of upgradeSlotOptions(card)) {
					for (const slot of option) optionSlots.add(canonicalSlot(slot));
				}
				if (card.type) optionSlots.add(canonicalSlot(card.type));
				if (optionSlots.has(canonicalSlot(rawSlot))) slotKey = originalKey;
			} else {
				slotKey = originalKey;
			}
		}
		if (!slotKey) slotKey = fallbackSlotKey(card, rawSlot);
		if (!grouped[slotKey]) grouped[slotKey] = [];
		grouped[slotKey].push(uid);
	}
	return grouped;
}

function normalizeObstacles(raw: unknown, catalog: BuildCatalog): string[] {
	if (raw === null || raw === undefined) return [];
	let items: unknown[];
	if (typeof raw === 'string') items = raw.split(',');
	else if (Array.isArray(raw)) items = raw;
	else return [];
	const lookup = new Map<string, string>();
	for (const entry of catalog.obstacles ?? []) {
		if (!entry?.id) continue;
		const id = String(entry.id).trim();
		if (!id) continue;
		lookup.set(id, id);
		lookup.set(id.toLowerCase(), id);
		const name = String(entry.name ?? '').trim();
		if (name) lookup.set(name.toLowerCase(), id);
	}
	const resolved: string[] = [];
	for (const item of items) {
		let value: unknown = item;
		if (item && typeof item === 'object' && !Array.isArray(item)) {
			const rec = item as Record<string, unknown>;
			value = rec.xws ?? rec.id ?? rec.name ?? '';
		}
		const text = String(value ?? '').trim();
		if (!text) continue;
		resolved.push(lookup.get(text) ?? lookup.get(text.toLowerCase()) ?? text);
	}
	return resolved;
}

export function normalizeSquad(raw: unknown, catalog: BuildCatalog): SquadDocument {
	if (!raw || typeof raw !== 'object' || Array.isArray(raw)) {
		throw new BuildCodecError('Squad document must be a JSON object.');
	}
	const rec = raw as Record<string, unknown>;
	const pilotsCatalog = catalog.pilots ?? {};
	const rawPilots = Array.isArray(rec.pilots) ? rec.pilots : [];
	const pilots: SquadPilot[] = [];

	for (const rawPilot of rawPilots) {
		let p: Record<string, unknown>;
		if (typeof rawPilot === 'string') p = { id: rawPilot, upgrades: {} };
		else if (rawPilot && typeof rawPilot === 'object') p = rawPilot as Record<string, unknown>;
		else continue;
		const rawId = String(p.id ?? p.xws ?? p.name ?? '');
		const pilotId = resolvePilotId(rawId, catalog);
		const pilotCard = pilotsCatalog[pilotId];
		const ship = resolveShip(String(p.ship ?? ''), pilotCard, catalog);
		const upgrades = normalizeUpgradesForPilot(p.upgrades, pilotCard, catalog);
		pilots.push({ id: pilotId, ship, upgrades });
	}

	let faction = normalizeFaction(rec.faction);
	if (!faction && pilots.length) {
		faction = String(pilotsCatalog[pilots[0].id]?.faction ?? '');
	}

	const vendor: Record<string, unknown> =
		rec.vendor && typeof rec.vendor === 'object' && !Array.isArray(rec.vendor)
			? { ...(rec.vendor as Record<string, unknown>) }
			: {};
	const existingMeta = vendor.m3tacron;
	if (existingMeta && typeof existingMeta === 'object' && !Array.isArray(existingMeta)) {
		vendor.m3tacron = { version: 1, ...(existingMeta as Record<string, unknown>) };
	} else {
		vendor.m3tacron = { version: 1 };
	}

	const rawName = rec.name ?? rec.sn ?? rec.squad_name ?? '';
	return {
		schema: SQUAD_SCHEMA,
		format: BUILD_FORMAT_STANDARD_XWA,
		faction,
		name: String(rawName),
		pilots,
		obstacles: normalizeObstacles(rec.obstacles, catalog),
		vendor,
	};
}

export function toXws(
	squad: SquadDocument,
	catalog: BuildCatalog,
	includeFixedUpgrades = true,
): Record<string, unknown> {
	const normalized = normalizeSquad(squad, catalog);
	const upgradesCatalog = catalog.upgrades ?? {};
	const pilots = normalized.pilots.map((pilot) => {
		const pilotCard = catalog.pilots?.[pilot.id];
		const upgrades: Record<string, string[]> = {};
		for (const [slot, items] of Object.entries(pilot.upgrades ?? {})) {
			upgrades[slot] = [...items];
		}
		if (includeFixedUpgrades && pilotCard?.is_standard_loadout) {
			for (const uid of pilotCard.standard_loadout ?? []) {
				const card = upgradesCatalog[uid];
				const slotKey = fallbackSlotKey(card);
				const bucket = upgrades[slotKey] ?? [];
				if (!bucket.includes(uid)) bucket.push(uid);
				upgrades[slotKey] = bucket;
			}
		}
		return {
			id: pilot.id,
			ship: pilot.ship || pilotCard?.ship || '',
			upgrades,
		};
	});
	const vendor = { ...(normalized.vendor ?? {}) };
	vendor.m3tacron = {
		...(typeof vendor.m3tacron === 'object' && vendor.m3tacron ? vendor.m3tacron : {}),
		version: 1,
		schema: SQUAD_SCHEMA,
		format: BUILD_FORMAT_STANDARD_XWA,
	};
	const xws: Record<string, unknown> = {
		name: normalized.name,
		faction: normalized.faction,
		pilots,
	};
	if (normalized.obstacles?.length) xws.obstacles = [...normalized.obstacles];
	xws.vendor = vendor;
	return xws;
}

function encodeBase64Url(text: string): string {
	const bytes = new TextEncoder().encode(text);
	let binary = '';
	for (const byte of bytes) binary += String.fromCharCode(byte);
	const g = globalThis as unknown as { btoa?: (s: string) => string };
	const b64 =
		typeof g.btoa === 'function'
			? g.btoa(binary)
			: (globalThis as unknown as { Buffer: { from: (b: Uint8Array) => { toString: (enc: string) => string } } }).Buffer.from(bytes).toString('base64');
	return b64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/g, '');
}

function decodeBase64Url(token: string): string {
	const normalized = token.replace(/-/g, '+').replace(/_/g, '/');
	const padded = normalized + '='.repeat((4 - (normalized.length % 4)) % 4);
	const g = globalThis as unknown as { atob?: (s: string) => string };
	let binary: string;
	if (typeof g.atob === 'function') {
		binary = g.atob(padded);
	} else {
		binary = (globalThis as unknown as { Buffer: { from: (s: string, enc: string) => { toString: (enc: string) => string } } }).Buffer.from(
			padded,
			'base64',
		).toString('binary');
	}
	const bytes = Uint8Array.from(binary, (c) => c.charCodeAt(0));
	return new TextDecoder().decode(bytes);
}

export function encodeShareD(squad: SquadDocument, catalog: BuildCatalog): string {
	const normalized = normalizeSquad(squad, catalog);
	const compact = {
		schema: SQUAD_SCHEMA,
		format: BUILD_FORMAT_STANDARD_XWA,
		faction: normalized.faction,
		name: normalized.name,
		pilots: normalized.pilots,
		obstacles: normalized.obstacles ?? [],
	};
	return encodeBase64Url(JSON.stringify(compact));
}

function extractD(value: string): string {
	let params: URLSearchParams | null = null;
	try {
		const url = new URL(value, 'https://m3tacron.local');
		params = url.searchParams;
	} catch {
		params = null;
	}
	if (params) {
		const d = params.get('d');
		if (d) return d;
	}
	if (value.startsWith('?')) {
		const d = new URLSearchParams(value.slice(1)).get('d');
		if (d) return d;
	}
	const match = /[?&]d=([^&#]+)/.exec(value);
	if (match) return decodeURIComponent(match[1]);
	throw new BuildCodecError('Link does not contain a squad document (?d=...).');
}

export function decodeShareD(tokenOrLink: string, catalog: BuildCatalog): SquadDocument {
	if (!tokenOrLink || !String(tokenOrLink).trim()) {
		throw new BuildCodecError('Share link is missing its squad data.');
	}
	let value = String(tokenOrLink).trim();
	if (value.includes('d=') || value.includes('/build') || value.startsWith('http') || value.includes('?')) {
		value = extractD(value).trim();
	}
	if (!/^[A-Za-z0-9_-]+={0,2}$/.test(value)) {
		throw new BuildCodecError('Invalid share-link squad data.');
	}
	try {
		const json = decodeBase64Url(value);
		const parsed = JSON.parse(json);
		if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
			throw new BuildCodecError('Share link did not contain a squad document.');
		}
		return normalizeSquad(parsed, catalog);
	} catch (error) {
		if (error instanceof BuildCodecError) throw error;
		throw new BuildCodecError(`Could not decode share link: ${error instanceof Error ? error.message : String(error)}`);
	}
}

export function buildSharePath(squad: SquadDocument, catalog: BuildCatalog): string {
	return `/build?d=${encodeShareD(squad, catalog)}`;
}

export function parseSquadInput(value: unknown, catalog: BuildCatalog): SquadDocument {
	if (value && typeof value === 'object' && !Array.isArray(value)) {
		return normalizeSquad(value, catalog);
	}
	if (typeof value !== 'string') {
		throw new BuildCodecError('Paste XWS JSON or a m3tacron share link.');
	}
	const text = value.trim();
	if (!text) throw new BuildCodecError('Paste XWS JSON or a m3tacron share link.');
	const lower = text.toLowerCase();
	if (lower.includes('yasb.app') || lower.includes('launchbaynext.app')) {
		throw new BuildCodecError(
			'YASB/Launch Bay Next links cannot be decoded here. Export XWS from that builder and paste it instead.',
		);
	}
	if (text.startsWith('{') || text.startsWith('[')) {
		let parsed: unknown;
		try {
			parsed = JSON.parse(text);
		} catch (error) {
			throw new BuildCodecError(`Invalid XWS JSON: ${error instanceof Error ? error.message : String(error)}`);
		}
		if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
			throw new BuildCodecError('XWS JSON must be an object.');
		}
		return normalizeSquad(parsed, catalog);
	}
	if (text.includes('d=') || text.includes('/build') || text.startsWith('http')) {
		return decodeShareD(text, catalog);
	}
	try {
		return decodeShareD(text, catalog);
	} catch {
		throw new BuildCodecError('Paste XWS JSON or a m3tacron /build?d= share link.');
	}
}

export function formatSquadText(
	squad: SquadDocument,
	catalog: BuildCatalog,
	validation?: ValidationResult,
): string {
	const normalized = normalizeSquad(squad, catalog);
	const result = validation ?? validateSquad(normalized, catalog);
	const lines: string[] = [];
	const name = normalized.name || 'Untitled squad';
	lines.push(`${name} (${normalized.faction || 'no faction'}) - ${result.points}/${result.budget} pts`);
	lines.push('');
	normalized.pilots.forEach((pilot, index) => {
		const card = catalog.pilots?.[pilot.id];
		const pRes = result.pilots?.[index];
		const shipName = catalog.ships?.[pilot.ship]?.name || card?.ship_name || pilot.ship || '';
		lines.push(
			`- ${card?.name || pilot.id} (${shipName}) - ${card?.cost ?? 0} pts, loadout ${pRes?.loadout_spent ?? 0}/${pRes?.loadout_cap ?? 0}`,
		);
		if (card?.is_standard_loadout) {
			const fixedNames = (card.standard_loadout ?? []).map(
				(uid) => catalog.upgrades?.[uid]?.name || uid,
			);
			if (fixedNames.length) lines.push(`  Standard loadout: ${fixedNames.join(', ')}`);
			return;
		}
		for (const [slot, items] of Object.entries(pilot.upgrades ?? {})) {
			for (const uid of items) {
				const upgrade = catalog.upgrades?.[uid];
				lines.push(`  ${slot}: ${upgrade?.name || uid} (${upgrade?.cost ?? 0})`);
			}
		}
	});
	const obstacleNames = new Map<string, string>();
	for (const entry of catalog.obstacles ?? []) {
		if (entry?.id) obstacleNames.set(entry.id, entry.name || entry.id);
	}
	const obstacles = (normalized.obstacles ?? []).map((id) => obstacleNames.get(id) || id);
	lines.push('');
	lines.push(obstacles.length ? `Obstacles: ${obstacles.join(', ')}` : 'Obstacles: none');
	return lines.join('\n').replace(/\n+$/, '') + '\n';
}
