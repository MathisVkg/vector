// The admin goal tester (pure, TASK-014 E): several goals, one frame, one test week per goal.

import type {
	GoalTestRequest,
	GoalTestResult,
	JobRead,
	Level,
	RatingRead,
	Weekday
} from '../api/types.js';
import { sortDays } from './form.js';

export interface TesterForm {
	goals: string[];
	weekStart: string;
	sessions: number;
	minutes: number;
	days: Weekday[];
	otherSportDays: Weekday[];
	level: Level | null; // null: the admin's own profile level
	/** TASK-021: plan with mobility on (default settings) */
	mobility?: boolean;
}

export const MAX_GOALS = 12;

export function toggleGoal(goals: string[], id: string): string[] {
	if (goals.includes(id)) return goals.filter((g) => g !== id);
	return goals.length >= MAX_GOALS ? goals : [...goals, id];
}

/** Problems that stop the test (message keys), [] when it can run. */
export function testerProblems(
	form: TesterForm
): { key: string; params: Record<string, string> }[] {
	const out: { key: string; params: Record<string, string> }[] = [];
	if (!form.goals.length) out.push({ key: 'tester_pick_goal', params: {} });
	if (form.days.length !== form.sessions) {
		out.push({ key: 'plan_pick_days', params: { n: String(form.sessions) } });
	}
	return out;
}

export function testerRequest(form: TesterForm): GoalTestRequest {
	const body: GoalTestRequest = {
		goals: [...form.goals],
		week_start: form.weekStart,
		sessions_per_week: form.sessions,
		max_session_min: form.minutes,
		days: sortDays(form.days),
		other_sport_days: sortDays(form.otherSportDays)
	};
	if (form.level) body.level = form.level;
	if (form.mobility) body.mobility = true;
	return body;
}

/** The finished test's columns, in the order the goals were asked. */
export function testerColumns(job: JobRead | null): GoalTestResult[] {
	if (!job || job.kind !== 'goal_test' || job.status !== 'done') return [];
	return job.result?.plans ?? [];
}

/** The latest rating per goal of one test job. */
export function ratingsByGoal(ratings: RatingRead[], jobId: number): Record<string, RatingRead> {
	const out: Record<string, RatingRead> = {};
	for (const r of ratings) {
		if (r.job_id !== jobId || !r.goal_id || r.rating === null) continue;
		const old = out[r.goal_id];
		if (!old || old.created_at < r.created_at) out[r.goal_id] = r;
	}
	return out;
}
