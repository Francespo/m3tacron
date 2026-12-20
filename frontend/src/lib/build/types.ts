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

/* -------------------------------------------------------------------------- */
/* Recommender v1 API contracts (m3ta-rec/v1)                                  */
/* -------------------------------------------------------------------------- */

export interface RecommenderEvidence {
	games: number;
	wins: number;
	win_rate: number;
	lists: number;
	show_badge: boolean;
}

export interface RecommenderNeuralMeta {
	model_version: string;
	predicted_wr_vs_meta?: number | null;
	sim_wr_vs_meta?: number | null;
	sim_games?: number | null;
	novelty_score?: number | null;
	synergy_highlights?: string[];
}

export type RecommenderSource = 'meta_v1' | 'neural_v2';
export type RecommenderSourceFilter = 'all' | 'meta_v1' | 'neural_v2';
export type RecommenderIncludeMode = 'all' | 'any';
export type RecommenderExcludeMode = 'any' | 'all';

export interface LoadoutRequest {
	pilot_xws: string;
	faction?: string | null;
	current_squad_xws?: Record<string, unknown> | string | null;
	exclude_cards?: string[];
	exclude_mode?: RecommenderExcludeMode;
	owned_card_ids?: string[] | null;
	exclude_signatures?: string[];
	count?: number;
	seed?: number;
	include_experimental?: boolean;
	source_filter?: RecommenderSourceFilter | null;
}

export interface LoadoutProposal {
	signature: string;
	source: RecommenderSource;
	upgrades: Record<string, string[]>;
	loadout_spent: number;
	adapted_for_points: boolean;
	score: number;
	diversity_tag: 'primary' | 'variant' | 'alternative' | string;
	evidence: RecommenderEvidence;
	neural_meta: RecommenderNeuralMeta | null;
}

export interface LoadoutResponse {
	schema_version: 'm3ta-rec/v1';
	points_revision: string;
	pilot_xws: string;
	loadout_budget: number;
	proposals: LoadoutProposal[];
}

export interface ListsRequest {
	faction?: string | null;
	include_pilots?: string[];
	include_ships?: string[];
	include_cards?: string[];
	include_mode?: RecommenderIncludeMode;
	exclude_cards?: string[];
	exclude_mode?: RecommenderExcludeMode;
	min_points?: number;
	max_points?: number;
	owned_card_ids?: string[] | null;
	limit?: number;
	offset?: number;
	include_experimental?: boolean;
	source_filter?: RecommenderSourceFilter | null;
}

export interface ListProposal {
	signature: string;
	faction?: string | null;
	xws: Record<string, unknown>;
	points: number;
	source: RecommenderSource;
	evidence: RecommenderEvidence;
	neural_meta: RecommenderNeuralMeta | null;
}

export interface ListsResponse {
	schema_version: 'm3ta-rec/v1';
	points_revision: string;
	lists: ListProposal[];
	total?: number | null;
	limit?: number | null;
	offset?: number | null;
}

export interface CompleteRequest {
	partial_squad_xws: Record<string, unknown> | string;
	exclude_cards?: string[];
	exclude_mode?: RecommenderExcludeMode;
	owned_card_ids?: string[] | null;
	max_points?: number;
	count?: number;
	include_experimental?: boolean;
	source_filter?: RecommenderSourceFilter | null;
}

export interface AddedPilot {
	id: string;
	ship: string;
}

export interface AddedUpgrade {
	pilot_id: string;
	slot: string;
	upgrade_xws: string;
}

export interface AddedDelta {
	pilots: AddedPilot[];
	upgrades: AddedUpgrade[];
	obstacles_defaulted: boolean;
}

export interface CompletionProposal {
	signature: string;
	source: RecommenderSource;
	xws: Record<string, unknown>;
	points: number;
	added: AddedDelta;
	adapted_for_points: boolean;
	evidence: RecommenderEvidence;
	neural_meta: RecommenderNeuralMeta | null;
}

export interface CompleteResponse {
	schema_version: 'm3ta-rec/v1';
	points_revision: string;
	proposals: CompletionProposal[];
}

export interface RecommenderConfigResponse {
	schema_version: 'm3ta-rec/v1';
	points_revision: string;
	badge_thresholds: { min_games?: number; min_lists?: number };
	recency: { days?: number; min_recent_games?: number; weight?: number };
	diversity: { mmr_lambda?: number };
	scoring?: Record<string, unknown>;
	pool?: Record<string, unknown>;
	neural_available: boolean;
	neural_enabled?: boolean;
	neural_bundle_configured?: boolean;
	experimental_enabled: boolean;
	snapshot_version?: string;
	built_at?: string | null;
	totals?: Record<string, unknown>;
}
