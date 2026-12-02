"""The brief the LLMPlanner sends to the model (compact JSON, aim ≤ 8k tokens, TASK-011).

Only facts the model needs: the goal, the profile, the days, the setup's capabilities, the rules
summary (set ranges per role already scaled by the week's modifier), the exercises that pass every
hard filter for this person, and recent training. No email, name or health details beyond the
joints a candidate list already respects.
"""

import json
from datetime import timedelta
from typing import Any

from app.exercises.models import Exercise
from app.planner.base import PlanContext
from app.plans.schema import WEEKDAYS, WeekModifier
from app.rules.models import Role
from app.validator.rules_math import (
    RuleContext,
    achievable_loads,
    allowed_roles,
    exclusion,
    fixed_block_seconds,
    sets_range,
    volume_maximum,
)

CANDIDATE_COLUMNS = [
    "id", "name", "pattern", "roles", "difficulty", "load", "unilateral", "measure",
    "primary_muscles", "joint_stress", "variants",
]  # fmt: skip


def candidates(ctx: PlanContext, rctx: RuleContext) -> list[Exercise]:
    """Every exercise passing the §10.1 hard filters for this person (pattern = its own) that
    can take at least one role (TASK-011b: its measure fits that role's dose)."""
    finisher = ctx.profile.finisher != "off"
    return [ex for ex in sorted(ctx.catalogue.exercises, key=lambda e: e.id)
            if exclusion(ex, ex.pattern, rctx) is None
            and allowed_roles(ex, rctx, finisher=finisher)]  # fmt: skip


def _row(ex: Exercise, rctx: RuleContext, finisher: bool, ids: set[str]) -> list[Any]:
    variants = {*ex.substitutes, ex.easier, ex.harder} & ids
    return [
        ex.id,
        ex.name,
        ex.pattern,
        "|".join(allowed_roles(ex, rctx, finisher=finisher)),
        ex.difficulty,
        ex.load,
        int(ex.unilateral),
        ex.measure,
        ",".join(ex.muscles.primary),
        ",".join(f"{j}:{v}" for j, v in sorted(ex.joint_stress.items()) if v),
        ",".join(sorted(v for v in variants if v)),
    ]


def _range(r) -> list[int] | None:
    return None if r is None else [r.min, r.max]


def doses(ctx: PlanContext, rctx: RuleContext, modifier: WeekModifier | None) -> dict[str, Any]:
    """Dose ranges per model role (and per pattern where the mode overrides the profile)."""
    s = ctx.rules.structure.llm_structure
    out: dict[str, Any] = {}

    def dose_row(profile: str, role: Role) -> dict[str, Any] | None:
        dose = ctx.rules.dosing.lookup(rctx.goal_mode, profile, rctx.level)
        if dose is None:
            return None
        # v3: the model only chooses the sets; the app sets reps / seconds, RIR and rest.
        per_rep = ctx.rules.session.set_time.default_sec_per_rep
        row: dict[str, Any] = {"sets": _range(sets_range(dose, role.value, modifier))}
        if dose.reps is not None:
            row["set_seconds"] = dose.reps.max * per_rep + dose.rest.min
        if dose.seconds is not None:
            row["timed_set_seconds"] = dose.seconds.max + dose.rest.min
        return row

    for name, mapping in s.roles.items():
        if mapping.dosing is None:
            continue
        out[name] = dose_row(mapping.dosing, mapping.role)
        for pattern, profile in s.mode_dosing.get(rctx.goal_mode, {}).get(name, {}).items():
            out[f"{name}:{pattern.value}"] = dose_row(profile, mapping.role)
    return out


def rules_summary(ctx: PlanContext, rctx: RuleContext, modifier: WeekModifier | None) -> dict:
    rules = ctx.rules
    s = rules.structure.llm_structure
    fin = rules.session.finisher
    level = rules.volume.levels[rctx.level]
    muscles = sorted({m for ex in ctx.catalogue.exercises for m in ex.muscles.primary})
    caps = {m: volume_maximum(rctx, m) for m in muscles}
    lower_caps = {m: v for m, v in caps.items() if v < level.maximum}
    return {
        "doses": doses(ctx, rctx, modifier),
        "doses_note": "role:pattern rows override the role row for that pattern",
        "time": {
            "max_minutes": rctx.max_session_min,
            "warmup_cooldown_s": fixed_block_seconds(rules),
            "item_seconds": "about sets * set_seconds of the role (unilateral: a bit more)",
            "finisher": f"rounds * {fin.formats.intervals.work + fin.formats.intervals.rest} s, "
            f"total {fin.duration.min}-{fin.duration.max} s",
        },
        "volume": {
            "count": "sets per muscle per week: primary 1, secondary 0.5 (finisher not counted)",
            "max_sets_per_muscle": level.maximum,
            "lower_caps": lower_caps,
        },
        "structure": {
            "work_items_per_session": [s.work_items_per_session.min, s.work_items_per_session.max],
            "min_main_items_per_session": s.min_main_items_per_session,
            "max_finishers_per_session": s.max_finishers_per_session,
            "max_same_exercise_per_week": s.same_exercise.max_per_week,
            "weekly_coverage": [
                {"patterns": [p.value for p in g.patterns], "role": g.role}
                for g in s.weekly_coverage
            ],
            "max_items_per_pattern_per_session": s.max_items_per_pattern_per_session,
            "no_linked_variants_in_session": (
                "two exercises listed in each other's `variants` never share a session"
                if s.no_linked_variants_in_session
                else None
            ),
            **(
                {
                    "climbing_push_vs_pull": (
                        "weekly sets of push items (h_push, v_push) at least the weekly sets "
                        "of pull items (h_pull, v_pull)"
                    )
                }
                if rctx.goal_mode.value == "climbing_complement"
                else {}
            ),
        },
        "finisher": ctx.profile.finisher,
        "spacing": "sessions are on the requested days (already spaced by the rules)",
        "week_type": (
            None
            if modifier is None
            else {"kind": modifier.kind, "sets_factor": modifier.sets_factor}
        ),  # fmt: skip
    }


def setup_summary(ctx: PlanContext) -> dict[str, Any]:
    caps = ctx.capabilities
    loads = {}
    for kind in ("dumbbell_pair", "dumbbell_single", "kettlebell", "barbell"):
        values = achievable_loads(caps, kind) or []
        if values:
            loads[kind] = [min(values), max(values)]
    return {
        "equipment": sorted(caps.equipment),
        "best_support": caps.support.value if caps.support else None,
        "load_ranges_kg": loads,
    }


def recent_training(ctx: PlanContext) -> dict[str, Any]:
    since = ctx.request.week_start - timedelta(weeks=4)
    rows = []
    for exercise_id, logs in sorted(ctx.log.by_exercise.items()):
        recent = [lg for lg in logs if lg.date >= since]
        if not recent:
            continue
        sets = [s for lg in recent for s in lg.sets]
        best = max(sets, key=lambda s: ((s.load_kg or 0), (s.reps or s.seconds or 0)))
        work = f"{best.seconds} s" if best.seconds else f"{best.reps} reps"
        best_text = work + (f" at {best.load_kg:g} kg" if best.load_kg else "")
        p = recent[0].prescribed
        rows.append({
            "id": exercise_id,
            "last": recent[0].date.isoformat(),
            "best": best_text,
            "rung": p.progression.rung if p and p.progression else "base",
        })  # fmt: skip
    return {
        "exercises": rows,
        "efforts": [e for _, e in ctx.log.efforts[:6] if e is not None],
        "climbing_days": sorted(d.isoformat() for d in ctx.log.climbing_days),
        "days_since_last_session": ctx.request.days_since_last_session,
    }


def build_brief(
    ctx: PlanContext,
    rctx: RuleContext,
    goal: str,
    modifier: WeekModifier | None,
    *,
    outline: dict | None = None,
    week_index: int | None = None,
    last_week: dict | None = None,
) -> dict[str, Any]:
    req = ctx.request
    finisher = ctx.profile.finisher != "off"
    cands = candidates(ctx, rctx)
    ids = {ex.id for ex in cands}
    brief: dict[str, Any] = {
        "goal": goal,
        "profile": {
            "level": ctx.profile.level.value,
            "goal_mode": req.goal_mode.value,
            "sessions_per_week": req.sessions_per_week,
            "max_session_min": req.max_session_min,
            "finisher": ctx.profile.finisher,
        },
        "request": {
            "week_start": req.week_start.isoformat(),
            "days": list(req.days),
            "dates": [
                (req.week_start + timedelta(days=WEEKDAYS.index(d))).isoformat() for d in req.days
            ],
        },
        "setup": setup_summary(ctx),
        "rules": rules_summary(ctx, rctx, modifier),
        "candidates": {
            "columns": CANDIDATE_COLUMNS,
            "rows": [_row(ex, rctx, finisher, ids) for ex in cands],
        },
        "recent_training": recent_training(ctx),
    }
    if outline is not None:
        brief["outline"] = outline
        brief["this_week"] = week_index
    if last_week is not None:
        brief["last_week"] = last_week
    return brief


def brief_text(brief: dict[str, Any]) -> str:
    return json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
