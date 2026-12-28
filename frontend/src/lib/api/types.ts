// Response types of the backend API (backend/app/api/*). Keep in sync with the Pydantic models.

export type Stability = 'low' | 'medium' | 'high';
export type Status = 'draft' | 'curated';
export type Load =
	| 'bodyweight'
	| 'dumbbell_pair'
	| 'dumbbell_single'
	| 'kettlebell'
	| 'barbell'
	| 'machine'
	| 'none';
export type Measure = 'reps' | 'seconds';
export type GoalMode = 'general_fitness' | 'climbing_complement';
export type Level = 'beginner' | 'intermediate';
export type Role = 'main' | 'secondary' | 'accessory' | 'finisher';

/** Every inner list is one requirement: at least one of its items is needed. */
export type EquipmentGroups = string[][];

// --- /health, /rules, /catalogue -------------------------------------------

export interface Health {
	status: 'ok';
	db: 'ok' | 'error';
	rules: string;
	/** TASK-020: the app version (VERSION file). */
	version: string;
}

/** TASK-020: the System page's running-app card (admin). */
export interface BackupStatus {
	status: 'ok' | 'error' | 'none' | 'unreadable';
	time?: string;
	file?: string;
	size_bytes?: number;
	message?: string;
	last_ok_time?: string;
	last_ok_size?: number;
	/** TASK-024: the last manual backup (missing: none yet) */
	last_manual_time?: string;
	last_manual_size?: number;
	/** TASK-024: when it runs and what is kept (`known`: false = the defaults) */
	schedule?: BackupSchedule;
	/** TASK-027: the last restore check (null: none yet) */
	restore_check?: RestoreCheck | null;
}

/** TASK-027: a backup restored into a temporary database, and its rows next to the live ones. */
export interface RestoreCheck {
	status: 'passed' | 'failed';
	time: string | null;
	file: string | null;
	duration_s: number | null;
	counts: Record<string, { backup: number | null; live: number | null }>;
	error: string | null;
}

export type BackupKind = 'nightly' | 'weekly' | 'manual' | 'start';
export type BackupAction = 'nightly' | 'backup' | 'delete' | 'restore_check';

export interface BackupItem {
	id: string;
	kind: BackupKind;
	created_at: string;
	size: number;
	ok: boolean;
	note: string | null;
	sha256: string | null;
	duration_s: number | null;
	error: string | null;
	downloadable: boolean;
	deletable: boolean;
}

export interface BackupsRead {
	configured: boolean;
	/** off: no actions (not set up, or an older backup image); silent: a request got no answer */
	service: 'ok' | 'off' | 'silent';
	status: BackupStatus | null;
	items: BackupItem[];
	/** the manual copies one more manual backup removes */
	replaces: BackupItem[];
	busy: {
		state: 'waiting' | 'running';
		action: BackupAction | null;
		id: string | null;
		since: string;
	} | null;
	last_request: {
		id: string;
		action: BackupAction | null;
		ok: boolean;
		time: string | null;
		error: string | null;
	} | null;
}

export interface BackupSchedule {
	known: boolean;
	time: string;
	tz: string;
	next_run: string | null;
	keep_daily: number;
	keep_weekly: number;
	keep_manual: number;
}

export interface SystemRead {
	version: string;
	rules_version: string;
	client_ip: string;
	scheme: string;
	lan: boolean;
	access: { enabled: boolean; team: string | null };
	allowed_hosts: string[];
	/** TASK-024: PUBLIC_URL (null = not set) and when the backend started */
	public_url?: string | null;
	require_cloudflare?: boolean;
	started_at?: string;
	backup: BackupStatus | null;
	signin_locks: { key: string; seconds: number; failures: number }[];
	errors: { time: string; logger: string; message: string; exception: string | null }[];
}

export interface RulesInfo {
	version: string;
	content_hash: string;
	files: string[];
}

export type DbSync = 'synced' | 'unchanged' | 'error' | 'skipped';

export interface PatternCoverage {
	total: number;
	curated: number;
	draft: number;
	bodyweight_low_stress: string[];
	bodyweight_low_stress_curated: string[];
	/** Rules §2: a curated bodyweight option, or a fallback chain to other patterns. */
	guarantee: 'bodyweight' | 'fallback';
	met: boolean;
	fallback_chain: string[];
}

export interface Vocab {
	version: string;
	muscles: string[];
	joints: string[];
	/** equipment id -> description */
	equipment: Record<string, string>;
	stability: Stability[];
}

export interface CatalogueInfo {
	version: string;
	content_hash: string;
	exercise_count: number;
	db_sync: DbSync;
	coverage: { patterns: Record<string, PatternCoverage>; warnings: string[] };
	/** Exercises removed from the catalogue but kept in the database; null = DB not readable. */
	deactivated: { id: string; name: string }[] | null;
	vocab: Vocab;
}

// --- auth, profile ------------------------------------------------------------------------

export type Finisher = 'auto' | 'always' | 'off';
export type Severity = 'mild' | 'severe';

export interface Profile {
	display_name: string;
	goal_mode: GoalMode; // the default goal's mode
	goal_id?: string | null; // TASK-014: the Plan sheet's default goal (the last one planned)
	level: Level;
	sessions_per_week: number;
	max_session_min: number;
	finisher: Finisher;
	bodyweight_kg: number | null;
	units: 'metric';
	locale: 'en';
	health_consent_at: string | null;
	/** TASK-017 "Rest times" and the time zone (null = not set yet). */
	rest_mode: RestMode;
	timezone: string | null;
	/** TASK-021: the mobility settings (null: never set, off). */
	mobility?: MobilitySettings | null;
	/** TASK-023: the first-login steps were done or skipped. */
	onboarding_done?: boolean;
}

export type RestMode = 'planned' | 'shorter' | 'longer';

export type ProfileUpdate = Partial<Omit<Profile, 'health_consent_at' | 'mobility'>>;

export interface Me {
	id: string;
	email: string;
	is_superuser: boolean;
	profile: Profile;
}

export interface Limitation {
	joint: string;
	severity: Severity;
	note: string | null;
}

// TASK-023: invite and reset links (only the token's hash is stored)
export type InviteStatus = 'pending' | 'used' | 'expired' | 'revoked';

export interface InviteRead {
	id: number;
	email: string | null;
	note: string | null;
	created_at: string;
	expires_at: string;
	used_at: string | null;
	used_by_email: string | null;
	revoked_at: string | null;
	status: InviteStatus;
}

/** A new link, shown once. `url` is null when PUBLIC_URL isn't set: add the page's origin. */
export interface LinkRead {
	url: string | null;
	path: string;
	expires_at: string;
}

export interface InviteCreated extends InviteRead {
	link: LinkRead;
	/** TASK-023 phase 2: the link was also mailed to the invite's address. */
	emailed?: boolean;
}

/** TASK-023 phase 2: what the login page offers. */
export interface AuthOptions {
	password_reset_by_email: boolean;
}

export interface EmailSend {
	at: string;
	kind: 'invite' | 'reset' | 'changed' | 'deleted' | 'test';
	ok: boolean;
	tries: number;
	error: string | null;
}

/** TASK-023 phase 2: System → Email. */
export interface EmailStatus {
	enabled: boolean;
	missing: string[];
	links: boolean;
	host: string | null;
	port: number;
	sender: string | null;
	reply_to: string | null;
	last: EmailSend | null;
	sent: number;
	failed: number;
}

export interface TokenCheck {
	state: InviteStatus | 'invalid';
	email?: string | null;
	expires_at?: string | null;
}

export type UserState = 'active' | 'deletion_pending' | 'inactive';

export interface UserListItem {
	id: string;
	email: string;
	display_name: string | null;
	is_superuser: boolean;
	is_active: boolean;
	created_at: string;
	last_login_at?: string | null;
	deleted_at?: string | null;
	purge_after?: string | null;
	state?: UserState;
}

// --- equipment setups ---------------------------------------------------------------------

export interface PlateRow {
	kg: number;
	count: number;
}

export interface DumbbellDetails {
	handle_kg: number;
	plates: PlateRow[];
	max_plates_per_side?: number;
}

export type ItemDetails =
	| DumbbellDetails
	| { weights_kg: number[] }
	| { bar_kg: number; plates: PlateRow[] }
	| { stability: Stability; label?: string }
	| Record<string, never>;

export interface SetupItemIn {
	equipment_id: string;
	quantity: number;
	details: ItemDetails;
}

export interface SetupItem extends SetupItemIn {
	id: number;
}

export interface Setup {
	id: number;
	name: string;
	/** the default setup */
	is_active: boolean;
	created_at: string;
	items: SetupItem[];
	/** TASK-026: hidden from the pickers, kept for the plans that use it */
	archived?: boolean;
	/** TASK-026: a plan or block uses it: it can be archived, not deleted */
	in_use?: boolean;
}

export interface LoadsRead {
	dumbbell_pair: number[];
	dumbbell_single: number[];
	kettlebell: number[];
	barbell: number[];
}

export interface Capabilities {
	setup_id: number;
	name: string;
	/** Available equipment ids, including `support` when the setup has a support. */
	equipment: string[];
	support: Stability | null;
	/** Every support with its stability and optional label. */
	supports: { stability: Stability; label: string | null }[];
	loads: LoadsRead;
}

// --- /exercises -------------------------------------------------------------

export interface ExerciseSummary {
	id: string;
	name: string;
	pattern: string;
	difficulty: number;
	load: Load;
	status: Status;
	primary_muscles: string[];
	equipment: EquipmentGroups;
	support: Stability | null;
	has_review_check: boolean;
	easier: string | null;
	harder: string | null;
}

export interface Exercise {
	id: string;
	name: string;
	pattern: string;
	difficulty: number;
	unilateral: boolean;
	measure: Measure;
	sec_per_rep: number | null;
	load: Load;
	equipment: EquipmentGroups;
	support: Stability | null;
	muscles: { primary: string[]; secondary: string[] };
	joint_stress: Record<string, number>;
	easier: string | null;
	harder: string | null;
	substitutes: string[];
	instructions: string[];
	source: { dataset: string; source_id: string | null; license: string; url: string | null };
	status: Status;
	review_notes: string | null;
}

// --- /rules/content ---------------------------------------------------------
// Only the parts the Rules page shows are typed in detail.

export interface Range {
	min: number;
	max: number;
}

export interface Slot {
	id: string;
	pattern: string;
	role: Role;
	dosing: string | null;
	optional: boolean;
}

export interface WeeklyLayout {
	weeks: string[][];
	min_rest_days_between: number;
	example_days: string[];
	/** 0.7.0: rest days between an upper and a lower session (null: not a split). */
	split_rest_days_between?: number | null;
}

export interface SlotChange {
	slot: string;
	replace_pattern: string | null;
	set_dosing: string | null;
	reason_code: string | null;
}

export interface Dose {
	sets: Range;
	reps: Range | null;
	seconds: Range | null;
	rir: Range;
	rest: Range;
	note: string | null;
}

/** Keys are `all`, or `beginner` / `intermediate`. */
export type DoseProfile = Record<string, Dose>;

export interface Block {
	name: string;
	duration: 'computed' | Range;
	roles: Role[];
	parts: Record<string, number> | null;
	optional: boolean;
}

export interface ReductionStep {
	step: number;
	action: 'remove' | 'rest_to_min' | 'sets_delta' | 'reject';
	role: Role | null;
	pattern: string | null;
	delta: number | null;
	not_in_modes: GoalMode[];
	message_key: string | null;
	reason_code: string | null;
}

export interface Rung {
	id: string;
	once: boolean;
	example: string | null;
	extension: { new_min: string; max_floor: number; max_offset: number } | null;
	tempo: { eccentric: number; pause: number } | null;
	restart: string | null;
}

export interface Stall {
	id: string;
	trigger: Record<string, number | boolean | null>;
	actions: string[];
	choose: 'all' | 'one';
	applies: string;
	duration_weeks: number | null;
}

export interface BreakBand {
	min_days: number;
	max_days: number | null;
	weeks: { sets_factor: number; rir_delta: number; load_increment_delta: number }[];
}

export interface ReasonCode {
	code: string;
	key: string;
	meaning: string;
	params: string[];
	sentence: string;
}

export interface RulesContent {
	version: string;
	content_hash: string;
	files: string[];
	rule_set: {
		goal_modes: GoalMode[];
		levels: Level[];
		limitation_severities: string[];
		inputs: {
			sessions_per_week: Range;
			max_session_min: Range;
			/** 0.7.1: the longest session per session count (keys are counts: 4 → 60). */
			max_session_min_by_sessions?: Record<string, number>;
		};
	};
	templates: {
		sessions: Record<string, { slots: Slot[]; region?: string | null }>;
		weekly_layouts: Record<string, WeeklyLayout>;
		/** 0.7.0: the patterns of each split region (upper, lower). */
		regions?: Record<string, string[]>;
		climbing_complement: {
			slot_changes: SlotChange[];
			added_slots: { after: string; slot: Slot; reason_code: string | null }[];
			[key: string]: unknown;
		};
	};
	resolved_sessions: Record<GoalMode, Record<string, Slot[]>>;
	session: {
		blocks: Block[];
		set_time: {
			formula: string;
			default_sec_per_rep: number;
			unilateral_counts_each_side: boolean;
		};
		budget: { max_total: string; hard: boolean };
		reduction_order: ReductionStep[];
		main_min_sets: number;
		finisher: {
			settings: string[];
			default_by_mode: Record<GoalMode, string>;
			auto_min_remaining: number;
			duration: Range;
			/** TASK-026: start by level, +step when completed, up to max. */
			rounds: {
				start: Record<Level, number>;
				min: number;
				max: number;
				step: number;
				deload_factor: number;
				new_block_delta: number;
			} | null;
			formats: { intervals: { work: number; rest: number }; emom: { interval: number } };
			examples: string[];
		};
	};
	dosing: Record<GoalMode, Record<string, DoseProfile>> & { units: Record<string, string> };
	volume: {
		counting: { primary: number; secondary: number };
		levels: Record<Level, { minimum: number; target: Range; maximum: number }>;
		below_minimum: string;
		above_maximum: string;
		mode_caps: Partial<
			Record<
				GoalMode,
				{ muscles: string[]; max_sets: number; applies: string; reason_code: string | null }[]
			>
		>;
		cap_exempt_muscles: string[];
	};
	recovery: Record<string, unknown>;
	progression: {
		double_progression: Record<string, string>;
		achievable_loads: Record<string, unknown>;
		load_cap_ladder: { applies_when: string; rungs: Rung[] };
		bodyweight: { rungs: string[] };
		ladder_skip: {
			skip_unavailable: boolean;
			max_difficulty_jump: number;
			before_bigger_jump: string[];
		};
		stalls: Stall[];
		blocks: { main_exercise_weeks: Range; accessories_rotate: string };
	};
	deload: {
		scheduled: {
			every_n_weeks: number;
			reset_gap_days: number;
			sets_factor: number;
			same_exercises: boolean;
			rir: number;
			reason_code: string | null;
		};
		reactive: { trigger: string; same_as: string; reason_code: string | null };
		return_after_break: { reason_code: string | null; bands: BreakBand[] };
	};
	selection: {
		filters: string[];
		difficulty: { scale: Range; cap_by_level: Record<Level, number> };
		joint_stress: { scale: Range; allowed_by_severity: Record<string, number> };
		pain_flag_days: number;
		scoring: {
			weights: Record<string, number>;
			variety_lookback_weeks: number;
			candidates_per_slot: number;
			candidates_when_llm_off: number;
		};
		substitution: Record<string, unknown>;
		support_stability: { levels: { id: Stability; description: string }[] };
		slot_fallbacks: { reason_code: string | null; chains: Record<string, string[]> };
	};
	reason_codes: { codes: ReasonCode[] };
	[section: string]: unknown;
}

// --- plans (TASK-007) -----------------------------------------------------------------------

export type Weekday = 'mon' | 'tue' | 'wed' | 'thu' | 'fri' | 'sat' | 'sun';
export type PlanStatus = 'draft' | 'active' | 'done' | 'ended' | 'archived';
/** TASK-017: what the app shows; an active plan of a later week is "planned". */
export type PlanState = 'draft' | 'planned' | 'active' | 'done' | 'ended' | 'archived';
export type PlanBlockName = 'main' | 'accessory' | 'finisher' | 'mobility'; // + mobility (TASK-021)

export interface ReasonRead {
	code: string;
	params: Record<string, string>;
	sentence: string;
}

export interface CandidateRead {
	exercise_id: string;
	name: string;
	score: number;
	/** Score parts 0..1: load_fit, continuity, variety, preference, time_cost. */
	parts: Record<string, number>;
}

export interface PlanItemRead {
	id: number;
	block: PlanBlockName;
	order: number;
	slot_id: string;
	slot_pattern: string;
	pattern: string;
	role: string;
	dosing_profile: string | null;
	exercise_id: string;
	name: string;
	unilateral: boolean;
	measure: Measure;
	sets: number;
	reps_min: number | null;
	reps_max: number | null;
	seconds_min: number | null;
	seconds_max: number | null;
	rir_min: number | null;
	rir_max: number | null;
	rest_sec: number;
	load_kg: number | null;
	load_hint: { load_type: Load; loads_kg: number[] } | null;
	progression?: Progression | null;
	/** 0.5.0: the dosing's tempo note (seconds lowering, pause). */
	tempo?: { eccentric: number; pause: number } | null;
	reasons: { code: string; params: Record<string, string> }[];
	reasons_text: ReasonRead[];
	candidates: { exercise_id: string; score: number; parts: Record<string, number> }[];
	candidates_named: CandidateRead[];
}

export interface PlanSessionRead {
	id: number;
	order: number;
	date: string;
	weekday: Weekday;
	template: string;
	estimated_min: number;
	fixed_blocks: { name: 'warmup' | 'cooldown'; duration_sec: number }[];
	items: PlanItemRead[];
	removed: { slot_id: string; pattern: string; reason: string }[];
	log_id?: number | null;
	log_status?: 'in_progress' | 'completed' | null;
	title?: string | null;
	focus?: string | null;
	/** TASK-021: a rest-day mobility session (M1 / M2) and its chosen length (10 / 15 min). */
	kind?: 'training' | 'mobility';
	length_min?: number | null;
}

export interface VolumeLine {
	sets: number;
	minimum: number;
	target_min: number;
	target_max: number;
	maximum: number;
}

export interface PlanRead {
	/** TASK-022: activation replaced a mobility-only week (a one-line notice) */
	replaced_mobility_only?: boolean;
	id: number;
	status: PlanStatus;
	state: PlanState;
	/** TASK-017: a set of the week before changed after this plan was made. */
	logs_changed?: boolean;
	week_start: string;
	planner: string;
	rules_version: string;
	created_at: string;
	activated_at: string | null;
	setup_id: number | null;
	/** TASK-026: the setup the plan was made for (its subtitle) */
	setup_name?: string | null;
	inputs: {
		goal_mode: GoalMode;
		level: Level;
		sessions_per_week: number;
		max_session_min: number;
		days: Weekday[];
		days_since_last_session: number | null;
		/** TASK-016 (§9): what the break rule was decided from (left out on older plans) */
		break_source?: BreakSource | null;
	} & Record<string, unknown>;
	modifier: {
		kind: 'return_from_break' | 'deload_week' | 'light_week';
		sets_factor: number;
		rir_delta: number;
		rir_fixed: number | null;
	} | null;
	volume: Record<string, VolumeLine>;
	/** `suppressed` (rules 0.4.1): a lighter week's warning, shown only in the goal tester. */
	warnings: { code: string; params: Record<string, string>; suppressed?: boolean }[];
	sessions: PlanSessionRead[];
	block_id?: number | null;
	week_index?: number | null;
	/** TASK-024: the rules version of the block's first week (null: not in a block) */
	block_rules_version?: string | null;
	planner_meta?: PlannerMeta | null;
	logged_sessions?: number;
	logged_sets?: number;
}

export interface BreakSource {
	source: 'logs' | 'entered' | 'previous_plan' | 'unknown';
	days: number | null;
}

export interface PlanListItem {
	id: number;
	status: PlanStatus;
	state: PlanState;
	week_start: string;
	planner: string;
	created_at: string;
	goal_mode: string;
	/** TASK-015: the plan's goal (null: an old plan, shown with its mode). */
	goal_id: string | null;
	sessions: number;
	block_id?: number | null;
	week_index?: number | null;
	logged_sessions?: number;
	logged_sets?: number;
	/** TASK-016: planned sessions with a completed log, and the week's last training day */
	completed_sessions?: number;
	last_day?: string | null;
}

/** The Plan sheet's goal fields (TASK-014). */
export interface GoalFields {
	goal_id?: string | null;
	other_sport_days?: Weekday[];
	extra_focus?: string | null;
	prefer?: string[];
	avoid?: string[];
	/** TASK-021: the mobility settings (Advanced); absent = the profile's. */
	mobility?: MobilitySettings | null;
}

// --- mobility (TASK-021) ----------------------------------------------------------------------

export type MobilityArea = 'hamstrings' | 'lower_back' | 'hips' | 'thoracic_shoulders';

export interface MobilitySettings {
	enabled: boolean;
	/** Hamstrings and lower back are always in. */
	areas?: MobilityArea[];
	in_sessions?: boolean;
	/** Rest-day sessions on these days; null = automatic (up to 3 non-training days). */
	rest_days?: Weekday[] | null;
	rest_min?: 10 | 15;
}

export interface MobilityCheck {
	id: number;
	date: string;
	toe_touch_cm: number | null;
	deep_squat_s: number | null;
	overhead_reach: 'wall' | 'almost' | 'no' | null;
}

export type MobilityCheckCreate = Omit<MobilityCheck, 'id' | 'date'> & { date?: string };

/** TASK-022: what a week of the sheet's choices would take (nothing is stored). */
export interface PlanEstimate {
	minutes: number[];
	about: number;
	/** TASK-024: the same, to the nearest 5 min */
	about_5: number;
}

/** TASK-022: "Mobility only" (one week; the strength plan isn't changed). */
export interface MobilityOnlyRequest {
	week_start: string;
	days: Weekday[];
	settings?: MobilitySettings;
}

export interface MobilityOnlyPreview {
	planned: boolean;
	plan_id: number | null;
	adds: string[];
	replaces: number;
	kept: number;
	skipped: string[];
}

export interface MobilityRead {
	settings: Required<MobilitySettings>;
	checks: MobilityCheck[];
	check_every_weeks: number;
	safety_key: string;
}

export type Feeling = 'looser' | 'same' | 'tighter';

/** The Plan sheet (TASK-014): the goal + the form; one week (`/plans/generate`) or a block. */
export interface GenerateRequest extends GoalFields {
	week_start?: string;
	sessions_per_week?: number;
	max_session_min?: number;
	days?: Weekday[];
	days_since_last_session?: number | 'unknown';
	test_skip_break?: boolean; // TASK-012: admin test toggle
	setup_id?: number | null; // TASK-026: null or absent = the default setup
}

// --- LLM assistant (TASK-009) ---------------------------------------------------------------

export interface ExplainRead {
	text: string;
	source: 'llm' | 'template';
	model: string | null;
}

export type LlmServer = 'ollama' | 'lm_studio' | 'openai_compatible' | 'unknown';

/** TASK-018: answered from memory; `checking` until the backend's first probe finished. */
export interface LlmStatus {
	enabled: boolean;
	server: LlmServer;
	base_url_host: string;
	model: string;
	reachable: boolean;
	checking: boolean;
	models: string[];
	model_available: boolean | null;
	checked_at: number | null;
	last_latency_ms: number | null;
	last_call_at: number | null;
	last_call_ok: boolean | null;
	last_call_feature: string | null;
}

export interface LlmCallRead {
	id: number;
	feature: string;
	model: string;
	prompt_version: string;
	valid: boolean;
	fallback: boolean;
	latency_ms: number;
	error: string | null;
	created_at: string;
	input: Record<string, unknown>;
	output: string | null;
}

// --- training logs (TASK-010) -----------------------------------------------------------------

/** §8 progression state of a plan item (ladder rung, "aim for" target). */
export interface Progression {
	rung: 'base' | 'extended' | 'tempo';
	target_reps: number | null;
	tempo_eccentric_s: number | null;
	tempo_pause_s: number | null;
	stall_sessions: number;
}

export interface SetRead {
	id: number;
	client_id: string;
	plan_item_id: number | null;
	exercise_id: string;
	name: string;
	set_index: number;
	reps: number | null;
	seconds: number | null;
	load_kg: number | null;
	rir: number | null;
	logged_at: string;
	warning: 'extra_set' | null;
}

export type SessionStatus = 'in_progress' | 'completed' | 'abandoned';

export interface SessionRead {
	id: number;
	plan_id: number | null;
	plan_session_id: number | null;
	template: string | null;
	date: string;
	status: SessionStatus;
	started_at: string;
	finished_at: string | null;
	effort: number | null;
	note: string | null;
	sets: SetRead[];
	pain: string[];
	sets_prescribed: number;
	kind?: 'training' | 'mobility';
	feeling?: Feeling | null;
}

export interface SessionSummary {
	id: number;
	plan_id: number | null;
	plan_session_id: number | null;
	template: string | null;
	date: string;
	status: SessionStatus;
	started_at: string;
	finished_at: string | null;
	duration_min: number | null;
	effort: number | null;
	sets_done: number;
	sets_prescribed: number;
	kind?: 'training' | 'mobility';
	feeling?: Feeling | null;
}

export interface SetValues {
	reps: number | null;
	seconds: number | null;
	load_kg: number | null;
	rir: number | null;
}

export interface SetCreate extends SetValues {
	client_id: string;
	plan_item_id: number;
}

export interface FinishBody {
	effort: number | null;
	note: string | null;
	pain: string[];
	feeling?: Feeling | null; // TASK-021: mobility sessions
}

export interface ExerciseHistory {
	exercise_id: string;
	sessions: {
		session_log_id: number;
		date: string;
		sets: SetRead[];
		best: SetRead | null;
		estimate: number | null;
	}[];
	best: SetRead | null;
	trend: 'up' | 'flat' | 'down' | null;
}

export interface HistorySummary {
	last_completed_date: string | null;
	last_loads: Record<string, number>;
}

export type Sport = 'climbing' | 'running' | 'cycling' | 'other';

export interface Activity {
	id: number;
	date: string;
	sport: Sport;
	intensity: number;
	minutes: number | null;
}

export interface ActivityCreate {
	date: string;
	sport: Sport;
	intensity: number;
	minutes: number | null;
}

// --- LLMPlanner: blocks, jobs, compare, ratings (TASK-011) ------------------------------------

export interface OutlineWeek {
	focus: string;
	intent: string;
	volume_level: 'low' | 'normal' | 'high';
	deload: boolean;
	emphasis?: string | null; // TASK-012: the week's focus preset (strategist blocks)
	/** TASK-015: the week's title as translation keys (older blocks have only `focus`). */
	title_keys?: string[];
	/** TASK-015: the template sentence when the model wrote none (null: `intent` is used). */
	intent_key?: string | null;
}

export interface BlockOutline {
	title: string;
	summary: string;
	/** TASK-015: used when `title` / `summary` are empty (no model). */
	title_key?: string;
	summary_key?: string;
	weeks: OutlineWeek[];
	session_pattern: string;
	key_exercises: string[];
}

export interface PlannerMeta {
	planner: 'llm' | 'rule_fallback' | 'rule' | 'strategist' | 'mobility_only';
	model?: string;
	brief_chars?: number;
	brief_tokens_est?: number;
	calls?: { feature: string; latency_ms: number; ok: boolean; error: string | null }[];
	repair_rounds?: number;
	violations_before_repair?: { count: number; codes: string[] };
	deterministic_repairs?: string[];
	texts_replaced?: number;
	fallback_reason?: string | null;
	week_note?: string | null;
	total_ms?: number;
	compare?: boolean;
	// TASK-013: block weeks of the strategist
	week_focus_view?: WeekFocusView | null;
	no_logs_last_week?: boolean;
	/** TASK-026: what a new block changed (week 1): exercise, the one it replaces, why. */
	block_changes?: BlockChange[];
	relaxed?: string[];
	// TASK-014: the strategy planned with (goal profile + form) and the goal tester's mark
	strategy?: PlanStrategy;
	goal_test?: { job_id: number; goal_id: string };
}

export interface BlockChange {
	slot: string;
	exercise_id: string;
	name: string;
	replaces: string;
	reason: 'block_rotation' | 'setup_change';
	unused_equipment: 'yes' | '';
}

/** What the plan page says about the week's focus (the outline's text, the preset, sets added). */
export interface WeekFocusView {
	week: number;
	focus: string | null;
	/** TASK-015: the week's title as translation keys. */
	title_keys?: string[] | null;
	preset: string;
	sets_added: number;
	/** TASK-020: why nothing changed (no set added). */
	none_reason?: {
		key: 'max_sets' | 'no_time' | 'weekly_max' | 'lighter_week';
		muscle?: string;
	};
}

export interface BlockWeek {
	week_index: number;
	plan_id: number;
	status: PlanStatus;
	week_start: string;
	planner_meta: PlannerMeta | null;
	modifier?: PlanRead['modifier'];
}

export interface BlockRead {
	id: number;
	goal: string;
	goal_id?: string | null; // TASK-014; null: an old block (continues as General fitness)
	start_week: string;
	weeks: number;
	outline: BlockOutline;
	options: Record<string, unknown>;
	model: string;
	planner?: 'llm' | 'strategist'; // 'llm': old assistant blocks (removed in TASK-013)
	strategy?: PlanStrategy | null;
	status: 'active' | 'completed' | 'archived';
	created_at: string;
	plans: BlockWeek[];
	logged_sessions: number;
	logged_sets: number;
	/** TASK-015: active or logged weeks a delete keeps as single weeks. */
	kept_weeks: number;
	/** TASK-026: the setup the block is planned for; its next weeks keep it */
	setup_id?: number | null;
	setup_name?: string | null;
}

export type JobStatus = 'queued' | 'running' | 'done' | 'failed' | 'stopped';
export type JobKind = 'block_start' | 'block_next_week' | 'goal_test';

export interface JobStep {
	key: string;
	status: 'running' | 'done' | 'failed';
	detail: string | null;
	at: string;
}

export interface GoalTestResult {
	goal_id: string;
	plan_id?: number;
	error?: string;
}

export interface JobRead {
	id: number;
	kind: JobKind;
	status: JobStatus;
	request: Record<string, unknown>;
	steps: JobStep[];
	result: {
		block_id?: number;
		plan_id?: number;
		week_index?: number;
		plans?: GoalTestResult[]; // goal_test
		frame?: Record<string, unknown>;
	} | null;
	error: string | null;
	created_at: string;
	started_at: string | null;
	finished_at: string | null;
}

export interface BlockRequest extends GenerateRequest {
	goal_text?: string | null; // "Describe your goal"
}

/** "Change goal or focus" on the block page (TASK-014). */
export interface GoalChange extends GoalFields {
	sessions_per_week?: number;
	max_session_min?: number;
	days?: Weekday[];
}

// --- goals (TASK-014) -----------------------------------------------------------------------

export type GoalGroup = 'general' | 'sport' | 'skill';

export interface GoalRead {
	id: string;
	label_key: string;
	description_key: string;
	group: GoalGroup;
	mode: GoalMode;
	presets: string[];
	required_patterns: string[];
	other_sport: {
		type: 'none' | 'climbing' | 'running' | 'team_sport' | 'racket_sport';
		ask_days: boolean;
		required: boolean;
	};
	extra_focus_allowed: boolean;
	/** 0.5.0: shortest session the goal can plan (the form offers no shorter one). */
	min_session_min?: number | null;
	/** 0.7.0: most sessions a week the goal plans (Back after a break: 3). */
	max_sessions?: number | null;
	/** 0.7.1: a longer minimum at this many sessions (get_stronger at 4: 45). */
	min_session_min_by_sessions?: Record<string, number>;
}

export interface GoalsRead {
	default_goal: string;
	profile_goal: string;
	goals: GoalRead[];
	presets: string[];
}

export interface SuggestedField {
	value: unknown;
	quote: string;
}

export interface SuggestResult {
	source: 'model' | 'unavailable';
	goal_id: SuggestedField | null;
	fields: Partial<
		Record<
			| 'other_sport_days'
			| 'sessions_per_week'
			| 'max_session_min'
			| 'training_days'
			| 'extra_focus'
			| 'mobility'
			| 'mobility_areas',
			SuggestedField
		>
	>;
	dropped: { field: string; reason: string }[];
	model: string | null;
	latency_ms: number;
	prompt_version: string | null;
	/** 0.7.1: a suggested length clamped to the session count (strategy note keys) */
	notes?: { key: string; params: Record<string, string> }[];
}

export interface GoalTestRequest {
	goals: string[];
	week_start?: string;
	sessions_per_week?: number;
	max_session_min?: number;
	days?: Weekday[];
	other_sport_days?: Weekday[];
	level?: Level;
	mobility?: boolean; // TASK-021
}

export interface RatingCreate {
	job_id: number | null;
	goal_id: string;
	plan_id: number | null;
	rating: number;
	note: string | null;
}

export interface RatingRead {
	id: number;
	created_at: string;
	job_id: number | null;
	preferred: string;
	goal_id: string | null;
	plan_id: number | null;
	rating: number | null;
	note: string | null;
}

// --- the plan strategy (TASK-012; TASK-014: built from the goal profile) ---------------------

/** A note on the plan page: `strategy_note_<key>` with its parameters. */
export interface StrategyNote {
	key: string;
	params: Record<string, string>;
}

export interface PlanStrategy {
	goal_id?: string | null;
	mode: 'general_fitness' | 'climbing_complement';
	sessions_per_week: number;
	max_session_min: number;
	days: Weekday[];
	external_activity: { type: string; days: Weekday[] };
	emphasis: string[];
	extra_focus?: string | null;
	required_patterns: string[];
	required_every_session?: string[];
	prefer_exercises: string[];
	avoid_exercises: string[];
	finisher: 'auto' | 'always' | 'never';
	summary?: string;
	notes: (StrategyNote | string)[]; // strings: strategies of TASK-012 / 013
	fallback?: boolean;
}
