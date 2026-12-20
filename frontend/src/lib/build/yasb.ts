/**
 * YASB XWA 50P URL encoder (mirrors backend/build/yasb.py).
 *
 * YASB permalinks use ?f=<faction>&d=v10ZsZ50Z...&sn=<name>&obs=<ids>.
 * The v10 payload references YASB's internal numeric pilot/upgrade ids, which
 * the server catalog exposes as `yasb_id`; Standard Loadout fixed upgrades
 * are implicit in YASB and therefore omitted from the ship payload.
 */
import type { BuildCatalog, SquadDocument } from './types';
import { normalizeSquad } from './codec';
import { flattenPilotUpgrades } from './rules';

export const YASB_BASE_URL = 'https://yasb.app/';
export const INFINITE_ARENAS_PRINTER_URL = 'https://infinitearenas.com/squadPrinter.php';
const YASB_UNNAMED_SQUAD = 'Unnamed Squadron';

export class YasbEncodeError extends Error {}

function cardYasbId(
	card: { id?: string; xws?: string; name?: string; yasb_id?: number | null } | undefined,
	kind: string,
): number {
	if (card && card.yasb_id !== undefined && card.yasb_id !== null) {
		const value = Number(card.yasb_id);
		if (Number.isInteger(value)) return value;
	}
	const label = card?.name || card?.id || card?.xws || '(unknown)';
	throw new YasbEncodeError(`YASB link is not available: no YASB ${kind} id for ${label}.`);
}

function factionDisplayName(rawFaction: string, catalog: BuildCatalog): string {
	const key = String(rawFaction || '').trim().toLowerCase();
	if (!key) throw new YasbEncodeError('Select a faction before opening this squad on YASB.');
	for (const faction of catalog.factions ?? []) {
		if (String(faction.xws || '').trim().toLowerCase() === key) return faction.name || faction.xws;
	}
	const compact = key.replace(/[^a-z0-9]/g, '');
	for (const faction of catalog.factions ?? []) {
		const name = String(faction.name || '');
		if (name.toLowerCase().replace(/[^a-z0-9]/g, '') === compact) return name;
	}
	throw new YasbEncodeError(`Unknown faction for YASB link: ${rawFaction}.`);
}

export function encodeYasbD(squad: SquadDocument, catalog: BuildCatalog): string {
	const normalized = normalizeSquad(squad, catalog);
	const pilots = normalized.pilots ?? [];
	if (!pilots.length) {
		throw new YasbEncodeError('Add at least one pilot before opening this squad on YASB.');
	}
	const pilotsCatalog = catalog.pilots ?? {};
	const upgradesCatalog = catalog.upgrades ?? {};
	const ships: string[] = [];
	for (const pilot of pilots) {
		const pilotCard = pilotsCatalog[pilot.id];
		if (!pilotCard) {
			throw new YasbEncodeError(
				`YASB link is not available: unknown pilot ${pilot.id || '(empty)'}.`,
			);
		}
		const pilotId = cardYasbId(pilotCard, 'pilot');
		if (pilotCard.is_standard_loadout) {
			ships.push(`${pilotId}X`);
			continue;
		}
		const upgradeIds: string[] = [];
		for (const [, uid] of flattenPilotUpgrades(pilot.upgrades)) {
			const card = upgradesCatalog[uid];
			if (!card) {
				throw new YasbEncodeError(`YASB link is not available: unknown upgrade ${uid}.`);
			}
			upgradeIds.push(String(cardYasbId(card, 'upgrade')));
		}
		ships.push(`${pilotId}X${upgradeIds.join('W')}`);
	}
	const points = Number(catalog.rules?.points_budget ?? 50) || 50;
	return `v10ZsZ${points}Z${ships.join('Y')}`;
}

export function buildYasbUrl(squad: SquadDocument, catalog: BuildCatalog): string {
	const normalized = normalizeSquad(squad, catalog);
	const factionName = factionDisplayName(normalized.faction, catalog);
	const dPayload = encodeYasbD(normalized, catalog);
	const name = String(normalized.name || '').trim() || YASB_UNNAMED_SQUAD;
	const obstacles = (normalized.obstacles ?? []).map((id) => String(id)).filter(Boolean);
	const obs = encodeURI(obstacles.join(','));
	return `${YASB_BASE_URL}?f=${encodeURIComponent(factionName)}&d=${encodeURI(dPayload)}&sn=${encodeURIComponent(name)}&obs=${obs}`;
}
