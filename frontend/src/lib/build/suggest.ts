/**
 * Deterministic one-click loadout helper: fills empty slots with legal,
 * affordable Standard upgrades while preserving the current squad's legality.
 */
import type {
	BuildCatalog,
	CatalogUpgrade,
	SquadDocument,
	SquadPilot,
} from './types';
import type { PilotSlotEntry } from './rules';
import {
	pilotSlotTiles,
	slotOptionsFit,
	slotXwsKeyForUpgrade,
	upgradeMatchesPilot,
	upgradeSlotOptionsForPilot,
	validateSquad,
} from './rules';
import { isWildcardSlot, slotXwsKey } from './slots';

export interface SuggestLoadoutResult {
	squad: SquadDocument;
	added: number;
	message: string;
}

function normName(value: unknown): string {
	return String(value ?? '')
		.trim()
		.toLowerCase()
		.replace(/\s+/g, ' ');
}

function cloneUpgrades(upgrades: Record<string, string[]> | undefined): Record<string, string[]> {
	return Object.fromEntries(
		Object.entries(upgrades ?? {}).map(([slot, items]) => [slot, [...items]]),
	);
}

function collectEntries(
	pilot: SquadPilot,
	catalog: BuildCatalog,
): PilotSlotEntry[] {
	const entries: PilotSlotEntry[] = [];
	for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
		(items ?? []).forEach((uid, itemIndex) => {
			const card = catalog.upgrades?.[uid];
			if (card) entries.push({ uid, slotKey, itemIndex, card });
		});
	}
	return entries;
}

function errorKeys(validation: ReturnType<typeof validateSquad>): Set<string> {
	return new Set(
		validation.errors.map(
			(issue) =>
				`${issue.code}|${issue.path ?? ''}|${issue.pilot_index ?? ''}|${issue.card_id ?? ''}`,
		),
	);
}

export function suggestPilotLoadout(
	squad: SquadDocument,
	catalog: BuildCatalog,
	pilotIndex: number,
	options: { ownedOnly?: boolean; isOwned?: (id: string) => boolean } = {},
): SuggestLoadoutResult {
	const pilot = squad.pilots[pilotIndex];
	if (!pilot) return { squad, added: 0, message: 'Select a ship first.' };
	const pilotCard = catalog.pilots?.[pilot.id];
	if (!pilotCard) return { squad, added: 0, message: 'Unknown pilot.' };
	if (pilotCard.is_standard_loadout) {
		return { squad, added: 0, message: 'Standard Loadout pilots use fixed upgrades.' };
	}

	const upgrades = cloneUpgrades(pilot.upgrades);
	let currentSquad: SquadDocument = {
		...squad,
		pilots: squad.pilots.map((entry, index) =>
			index === pilotIndex ? { ...entry, upgrades } : entry,
		),
	};
	const baselineErrors = errorKeys(validateSquad(squad, catalog));
	const equippedIds = new Set<string>();
	const equippedNames = new Set<string>();
	for (const entry of collectEntries(currentSquad.pilots[pilotIndex], catalog)) {
		equippedIds.add(entry.uid);
		equippedNames.add(normName(entry.card.name || entry.uid));
	}

	const allUpgrades = Object.values(catalog.upgrades ?? {});
	let added = 0;

	for (let iteration = 0; iteration < 16; iteration++) {
		const currentPilot = currentSquad.pilots[pilotIndex];
		const entries = collectEntries(currentPilot, catalog);
		const tiles = pilotSlotTiles(pilotCard, entries);
		const emptyTiles = tiles.filter((tile) => !tile.card);
		if (!emptyTiles.length) break;

		const available = new Map<string, number>();
		for (const tile of emptyTiles) {
			available.set(tile.slot, (available.get(tile.slot) ?? 0) + 1);
		}
		const spent = entries.reduce((sum, entry) => sum + Number(entry.card.cost ?? 0), 0);
		const remaining = Number(pilotCard.loadout ?? 0) - spent;
		if (remaining <= 0) break;

		const otherCards = entries.map((entry) => entry.card);
		const candidates = allUpgrades
			.filter((card) => {
				if (!card.standard || card.standard_loadout_only) return false;
				if (equippedIds.has(card.id)) return false;
				if (equippedNames.has(normName(card.name || card.id))) return false;
				if (Number(card.cost ?? 0) > remaining) return false;
				if (options.ownedOnly && !(options.isOwned?.(card.id) ?? false)) return false;
				if (!upgradeMatchesPilot(card, pilotCard, otherCards)) return false;
				const slotOptions = upgradeSlotOptionsForPilot(card, pilotCard);
				if (!slotOptions.length) return false;
				return slotOptions.some((option) => slotOptionsFit(option, available));
			})
			.sort(
				(a, b) =>
					Number(b.cost ?? 0) - Number(a.cost ?? 0) ||
					a.name.localeCompare(b.name) ||
					a.id.localeCompare(b.id),
			);

		let picked: { card: CatalogUpgrade; slotKey: string } | null = null;
		for (const card of candidates) {
			const optionsList = upgradeSlotOptionsForPilot(card, pilotCard);
			const fitting = optionsList.find((option) => slotOptionsFit(option, available)) ?? optionsList[0];
			if (!fitting?.length) continue;
			const slotKey =
				fitting.length > 1 && !isWildcardSlot(fitting[0])
					? slotXwsKey(fitting[0])
					: slotXwsKeyForUpgrade(card);
			const nextUpgrades = cloneUpgrades(currentPilot.upgrades);
			nextUpgrades[slotKey] = [...(nextUpgrades[slotKey] ?? []), card.id];
			const trialSquad: SquadDocument = {
				...currentSquad,
				pilots: currentSquad.pilots.map((entry, index) =>
					index === pilotIndex ? { ...entry, upgrades: nextUpgrades } : entry,
				),
			};
			const trialValidation = validateSquad(trialSquad, catalog);
			const pilotErrors = trialValidation.pilots?.[pilotIndex]?.errors ?? [];
			if (pilotErrors.length > 0) continue;
			const trialErrorKeys = errorKeys(trialValidation);
			let introducedError = false;
			for (const key of trialErrorKeys) {
				if (!baselineErrors.has(key)) {
					introducedError = true;
					break;
				}
			}
			if (introducedError) continue;
			picked = { card, slotKey };
			break;
		}

		if (!picked) break;
		const nextUpgrades = cloneUpgrades(currentPilot.upgrades);
		nextUpgrades[picked.slotKey] = [...(nextUpgrades[picked.slotKey] ?? []), picked.card.id];
		currentSquad = {
			...currentSquad,
			pilots: currentSquad.pilots.map((entry, index) =>
				index === pilotIndex ? { ...entry, upgrades: nextUpgrades } : entry,
			),
		};
		equippedIds.add(picked.card.id);
		equippedNames.add(normName(picked.card.name || picked.card.id));
		added++;
	}

	return {
		squad: currentSquad,
		added,
		message: added
			? `Added ${added} upgrade${added === 1 ? '' : 's'} to ${pilotCard.name}.`
			: `No affordable legal upgrades found for ${pilotCard.name}.`,
	};
}
