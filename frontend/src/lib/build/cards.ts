/**
 * Image/artwork/effect helpers shared by the card-centric builder UI.
 * Catalog entries already carry Infinite Arenas full-card images and
 * artwork crops from the generated manifests.
 */
import type { CatalogPilot, CatalogUpgrade, CatalogUpgradeSide } from './types';

export function upgradeSides(card: CatalogUpgrade | null | undefined): CatalogUpgradeSide[] {
	return (card?.sides ?? []).filter(
		(side): side is CatalogUpgradeSide => Boolean(side && (side.ability || side.title || side.artwork)),
	);
}

export function upgradeImage(card: CatalogUpgrade | null | undefined): string {
	if (!card) return '';
	return card.image || card.sides?.find((side) => side.image)?.image || '';
}

export function upgradeArtwork(card: CatalogUpgrade | null | undefined): string {
	if (!card) return '';
	return (
		card.sides?.find((side) => side.artwork)?.artwork ||
		card.artwork ||
		card.sides?.find((side) => side.image)?.image ||
		upgradeImage(card)
	);
}

export function upgradeEffectText(card: CatalogUpgrade | null | undefined): string {
	if (!card) return '';
	const abilities = upgradeSides(card)
		.map((side) => String(side.ability ?? '').trim())
		.filter(Boolean);
	return [...new Set(abilities)].join(' ');
}

export function pilotImage(pilot: CatalogPilot | null | undefined): string {
	if (!pilot) return '';
	return pilot.image || pilot.artwork || '';
}

export function pilotArtwork(pilot: CatalogPilot | null | undefined): string {
	if (!pilot) return '';
	return pilot.artwork || pilot.image || '';
}

export function pilotEffectText(pilot: CatalogPilot | null | undefined): string {
	if (!pilot) return '';
	return String(pilot.ability ?? '').trim();
}

export function upgradeSideAbilityText(side: CatalogUpgradeSide | null | undefined): string {
	return String(side?.ability ?? '').trim();
}
