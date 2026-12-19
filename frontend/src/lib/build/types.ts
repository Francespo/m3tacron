/**
 * Contracts for the /build feature (mirrors backend/build/schemas.py).
 * Squads store card identities only; costs and legality are always recalculated.
 */

export const SQUAD_SCHEMA = 'm3tacron.squad.v1';
export const BUILD_FORMAT_STANDARD_XWA = 'standard_xwa';

export interface SquadPilot {
	id: string;
	ship: string;
	upgrades: Record<string, string[]>;
}

export interface PickerRequest {
	pilotIndex: number;
	slotFilter?: string;
	replace?: { slotKey: string; uid: string; itemIndex: number };
}

export interface SquadDocument {
	schema: string;
	format: string;
	faction: string;
	name: string;
	pilots: SquadPilot[];
	obstacles: string[];
	vendor?: Record<string, unknown>;
}

export interface BuildRules {
	squad_format: string;
	points_system: string;
	points_budget: number;
	min_points: number;
	min_ships: number;
	max_ships: number;
	obstacles_required: number;
	faction_mode: string;
}

export interface BuildFormatInfo {
	id: string;
	label: string;
	game: string;
	ruleset: string;
	points_system: string;
	points_budget: number;
}

export interface CatalogFaction {
	xws: string;
	name: string;
	icon?: string;
}

export interface CatalogObstacle {
	id: string;
	xws: string;
	name: string;
	category?: string;
	type?: string;
	sources?: string[];
	standard?: boolean;
}

export interface CatalogShip {
	xws: string;
	name: string;
	size: string;
	icon?: string;
	stats?: Array<Record<string, unknown>>;
	actions?: Array<Record<string, unknown>>;
	factions?: string[];
	has_standard_pilots?: boolean;
}

export interface CatalogPilot {
	id: string;
	xws: string;
	name: string;
	caption?: string;
	ship: string;
	ship_name?: string;
	ship_size?: string;
	ship_icon?: string;
	faction: string;
	initiative?: number;
	limited?: number;
	restricted?: number;
	cost: number;
	loadout?: number;
	slots?: string[];
	keywords?: string[];
	charges?: Record<string, unknown> | null;
	force?: Record<string, unknown> | null;
	ability?: string;
	text?: string;
	ship_ability?: { name?: string; text?: string } | null;
	ship_actions?: Array<Record<string, unknown>>;
	arcs?: Record<string, number>;
	stats?: Record<string, number>;
	image?: string;
	artwork?: string;
	standard?: boolean;
	extended?: boolean;
	standard_loadout?: string[] | null;
	is_standard_loadout?: boolean;
	yasb_id?: number | null;
}

export interface CatalogUpgradeSide {
	title?: string;
	type?: string;
	ability?: string;
	slots?: string[];
	image?: string;
	artwork?: string;
	grants?: Array<Record<string, unknown>>;
}

export interface CatalogUpgrade {
	id: string;
	xws: string;
	name: string;
	limited?: number;
	restricted?: number;
	cost: number;
	type?: string;
	slot_category?: string;
	slots?: string[];
	slot_options?: string[][];
	slot_grants?: Array<{ slot: string; amount: number }>;
	restrictions?: Array<Record<string, unknown>>;
	requirements?: string[];
	sides?: CatalogUpgradeSide[];
	standard?: boolean;
	extended?: boolean;
	standard_loadout_only?: boolean;
	image?: string;
	artwork?: string;
	yasb_id?: number | null;
}

export interface BuildCatalog {
	schema_version: string;
	format: string;
	game: string;
	ruleset: string;
	points_system: string;
	version: string;
	points_date: string;
	manifest_hash: string;
	rules: BuildRules;
	factions: CatalogFaction[];
	ships: Record<string, CatalogShip>;
	pilots: Record<string, CatalogPilot>;
	upgrades: Record<string, CatalogUpgrade>;
	obstacles: CatalogObstacle[];
	default_obstacles: string[];
}

export interface ValidationIssue {
	code: string;
	message: string;
	path?: string;
	pilot_index?: number | null;
	card_id?: string | null;
	requirements?: string[];
}

export interface ValidatedUpgrade {
	id: string;
	slot: string;
	name: string;
	type?: string;
	cost: number;
	fixed: boolean;
	image?: string;
	limited?: number;
	restricted?: number;
}

export interface PilotValidationResult {
	index: number;
	pilot_id: string;
	name: string;
	ship: string;
	faction: string;
	points: number;
	loadout_cap: number;
	loadout_spent: number;
	loadout_remaining: number;
	slots: string[];
	upgrades: ValidatedUpgrade[];
	errors: ValidationIssue[];
	warnings: ValidationIssue[];
}

export interface ValidationResult {
	legal: boolean;
	format: string;
	points: number;
	budget: number;
	min_points: number;
	remaining_points: number;
	ship_count: number;
	min_ships: number;
	max_ships: number;
	pilots: PilotValidationResult[];
	errors: ValidationIssue[];
	warnings: ValidationIssue[];
}

export interface ValidateResponse {
	format: string;
	points_date: string;
	manifest_hash: string;
	squad: SquadDocument;
	result: ValidationResult;
}

export interface ProofThresholds {
	min_lists: number;
	min_games: number;
}

export interface BuildFeatures {
	suggestions: boolean;
	discovery: boolean;
}

export interface BuildConfig {
	schema_version: string;
	format: string;
	format_info: BuildFormatInfo;
	points_date: string;
	manifest_hash: string;
	features: BuildFeatures;
	discovery_enabled: boolean;
	suggestion_provider: string;
	proof_thresholds: ProofThresholds;
	default_obstacles: string[];
}

/* -------------------------------------------------------------------------- */
/* Provider-neutral suggestion contracts (P2 APIs plug into these)             */
/* -------------------------------------------------------------------------- */

export type SuggestionKind = 'loadout' | 'squad' | 'completion';

export interface SuggestionProofPool {
	date_start?: string | null;
	date_end?: string | null;
	sources: string[];
}

export interface SuggestionProof {
	sample_size: number;
	lists: number;
	games: number;
	wins: number;
	win_rate: number;
	pool: SuggestionProofPool;
	points_era: string;
}

export interface SuggestionContext {
	faction?: string | null;
	ship?: string | null;
	pilot?: string | null;
	include: string[];
	exclude: string[];
	budget: number;
	collection?: string[] | null;
}

export interface SuggestionItem {
	id: string;
	kind: SuggestionKind;
	squad: SquadDocument;
	rank: number;
	proof: SuggestionProof | null;
}

export interface SuggestionSet {
	schema_version: string;
	format: string;
	points_date: string;
	manifest_hash: string;
	generated_at: string;
	context: SuggestionContext;
	items: SuggestionItem[];
}
