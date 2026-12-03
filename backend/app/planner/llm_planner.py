"""LLMPlanner (TASK-011): a language model designs the week; vector keeps safety and coherence.

    outline(ctx, goal)        -> a 4-week block outline (focus, intent, volume, deload)
    week(ctx, goal, outline)  -> one validated week

A week goes: brief → model plan (exercises, roles, sets; the app doses) → validate (every §12
check + `llm_structure`) → model repair rounds (`LLM_PLANNER_REPAIR_ROUNDS`, default 1) only for
the issues the model fixes better than code (exercise choice, coverage, duplicates, item counts,
structure) → deterministic repair for everything left (doses, time, volume …) → loads and
targets from the logs (`progression.py`) → time fill (0.2.1, soft) → validate. If anything is
still wrong, or the model is off, slow or returns garbage, the RulePlanner plans the week
(`rule_fallback`). Nothing unvalidated is returned.
"""

import asyncio
import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.llm_gateway import client
from app.llm_gateway.prompts import load_prompt
from app.planner.base import PlanContext, PlanRejected
from app.planner.llm_brief import brief_text, build_brief, candidates
from app.planner.llm_convert import (
    Converted,
    apply_progression,
    convert,
    safe_text,
    safe_texts,
    violation_text,
)
from app.planner.llm_repair import Repair, with_candidates
from app.planner.llm_schema import LIMITS, BlockOutline, WeekPlan
from app.planner.rule_planner import RulePlanner, _Run
from app.plans.schema import PlanDraft, PlanWarning, WeekModifier
from app.validator import validate_plan

# Violations the model is asked to fix (TASK-011b). Everything else (dose, time, volume, load)
# goes straight to the deterministic repair: the code fixes those reliably.
MODEL_CODES = {"exercise", "structure", "pain", "support"}
Step = Callable[[str, str, str | None], Awaitable[None]]  # (key, status, detail)


async def _no_step(_key: str, _status: str, _detail: str | None) -> None:
    return None


@dataclass
class WeekResult:
    draft: PlanDraft
    meta: dict[str, Any]
    notes: dict[tuple[int, str], str] = field(default_factory=dict)
    sessions: dict[int, dict[str, str | None]] = field(default_factory=dict)
    fallback: bool = False


@dataclass
class OutlineResult:
    outline: dict[str, Any]
    meta: dict[str, Any]
    from_model: bool


def planner_model() -> str:
    s = get_settings()
    return (s.LLM_PLANNER_MODEL or s.LLM_MODEL).strip()


def template_outline() -> dict[str, Any]:
    """Used when the model can't write the outline: a plain progressive block."""
    levels = ["normal", "normal", "high", "low"]
    return {
        "title": "Four-week block",
        "summary": "A steady block: two normal weeks, a harder third week and a lighter fourth.",
        "weeks": [
            {"focus": f"Week {i + 1}", "intent": "", "volume_level": lv, "deload": i == 3}
            for i, lv in enumerate(levels)
        ],
        "session_pattern": "",
        "key_exercises": [],
    }


class LLMPlanner:
    name = "llm"

    def __init__(self, user_id: uuid.UUID | None = None, on_step: Step | None = None) -> None:
        self.user_id = user_id
        self.step = on_step or _no_step

    # --- Planner interface (sync, for scripts) ----------------------------------------------

    def plan_week(self, ctx: PlanContext) -> PlanDraft:
        return asyncio.run(self.week(ctx, goal="")).draft

    # --- model calls ------------------------------------------------------------------------

    async def _call(self, feature: str, user: str, schema, calls: list, log: dict,
                    max_tokens: int | None = None):  # fmt: skip
        prompt = load_prompt(feature)
        settings = get_settings()
        result = await client.call(
            feature=feature,
            prompt=prompt,
            system=prompt.render(),
            user=user,
            schema=schema,
            log_input=log,
            user_id=self.user_id,
            model=planner_model(),
            timeout=settings.LLM_PLANNER_TIMEOUT_S,
            max_tokens=max_tokens or settings.LLM_PLANNER_MAX_TOKENS,
        )
        calls.append({"feature": feature, "latency_ms": result.latency_ms,
                      "ok": result.value is not None, "error": result.error,
                      "truncated": result.truncated})  # fmt: skip
        return result

    # --- outline ----------------------------------------------------------------------------

    async def outline(self, ctx: PlanContext, goal: str) -> OutlineResult:
        await self.step("outline", "running", None)
        run = _Run(ctx)
        brief = build_brief(ctx, run.rctx, goal, None)
        presets: set[str] = set()
        if ctx.strategy is not None:  # strategist blocks (TASK-012): the outline follows it
            st = ctx.strategy
            presets = set(st.emphasis)
            brief["strategy"] = {
                "summary": st.summary,
                "emphasis": list(st.emphasis),
                "required_patterns": list(st.required_patterns),
                "external_activity": st.external_activity.model_dump(),
            }
        text = brief_text(brief)
        calls: list = []
        meta: dict[str, Any] = {
            "brief_chars": len(text),
            "brief_tokens_est": len(text) // 4,
            "calls": calls,
            "prompt_version": load_prompt("planner_outline").version,
        }
        log = {"goal": goal, "brief_chars": len(text), "brief": brief}
        res = await self._call("planner_outline", text, BlockOutline, calls, log)
        if res.value is None:
            await self.step("outline", "done", "template outline (the assistant did not answer)")
            meta["fallback_reason"] = res.error
            return OutlineResult(template_outline(), meta, False)
        o = res.value
        cat = ctx.catalogue
        allowed = {e.id for e in candidates(ctx, run.rctx)}
        out = template_outline()
        out["title"] = safe_text(o.title, cat, set(), out["title"], allow_week_digits=True,
                                 max_chars=LIMITS["outline_title"]).text  # fmt: skip
        out["summary"] = safe_text(o.summary, cat, set(), "", allow_week_digits=True,
                                   max_chars=LIMITS["outline_summary"]).text  # fmt: skip
        out["session_pattern"] = safe_text(o.session_pattern, cat, set(), "",
                                           allow_week_digits=True,
                                           max_chars=LIMITS["session_pattern"]).text  # fmt: skip
        out["key_exercises"] = [e for e in o.key_exercises if e in allowed][:8]
        out["weeks"] = [
            {
                "focus": safe_text(
                    w.focus,
                    cat,
                    set(),
                    f"Week {i + 1}",
                    allow_week_digits=True,
                    max_chars=LIMITS["week_focus"],
                ).text,
                "intent": safe_text(
                    w.intent,
                    cat,
                    set(),
                    "",
                    allow_week_digits=True,
                    max_chars=LIMITS["week_intent"],
                ).text,  # fmt: skip
                "volume_level": w.volume_level,
                "deload": w.deload,
                "emphasis": w.emphasis if w.emphasis in presets else None,
            }
            for i, w in enumerate(o.weeks)
        ]
        await self.step("outline", "done", out["title"])
        return OutlineResult(out, meta, True)

    # --- week -------------------------------------------------------------------------------

    def _modifier(self, run: _Run, outline: dict | None, week_index: int | None):
        mod = run._modifier()
        if mod is None and outline and week_index:
            weeks = outline.get("weeks") or []
            if 0 < week_index <= len(weeks) and weeks[week_index - 1].get("deload"):
                d = run.rules.deload
                mod = WeekModifier(
                    kind="deload_week",
                    reason_code=d.scheduled.reason_code or "deload_week",
                    sets_factor=d.scheduled.sets_factor,
                    rir_fixed=d.scheduled.rir,
                )
        return mod

    def _validate(self, conv: Converted, ctx: PlanContext) -> tuple[list[str], list[str]]:
        """All problems, and the ones for the model (missing sessions + MODEL_CODES)."""
        violations = validate_plan(conv.draft, ctx.rules, ctx.catalogue)
        self._codes = sorted({v.code for v in violations})
        texts = [(v.code, violation_text(v, conv.draft)) for v in violations]
        every = [*conv.problems, *(x for _, x in texts)]
        model = [*conv.problems, *(x for c, x in texts if c in MODEL_CODES)]
        return every, model

    async def week(
        self,
        ctx: PlanContext,
        goal: str,
        *,
        outline: dict | None = None,
        week_index: int | None = None,
        last_week: dict | None = None,
    ) -> WeekResult:
        label = f"week {week_index}" if week_index else "the week"
        started = time.monotonic()
        run = _Run(ctx)
        run.modifier = self._modifier(run, outline, week_index)
        rctx = run.rctx
        brief = build_brief(ctx, rctx, goal, run.modifier, outline=outline,
                            week_index=week_index, last_week=last_week)  # fmt: skip
        text = brief_text(brief)
        calls: list = []
        meta: dict[str, Any] = {
            "planner": "llm",
            "model": planner_model(),
            "prompt_versions": {
                k: load_prompt(k).version
                for k in ("planner_week", "planner_repair", "planner_outline")
            },  # fmt: skip
            "brief_chars": len(text),
            "brief_tokens_est": len(text) // 4,
            "calls": calls,
            "repair_rounds": 0,
            "repair_rounds_allowed": get_settings().LLM_PLANNER_REPAIR_ROUNDS,
            "violations_before_repair": {"count": 0, "codes": []},
            "deterministic_repairs": [],
            "time_fill": [],
            "texts_replaced": 0,
            "week_index": week_index,
        }
        await self.step("week", "running", f"Planning {label}")
        res = await self._call("planner_week", text, WeekPlan, calls,
                               {"goal": goal, "week": week_index, "brief_chars": len(text),
                                "brief": brief})  # fmt: skip
        if res.value is None:
            await self.step("week", "failed", res.error)
            reason = f"the assistant's plan could not be read ({res.error})"
            return self._fallback(ctx, meta, reason, started)
        await self.step("week", "done", None)
        week_plan = res.value
        conv = convert(week_plan, ctx, rctx, run.modifier)
        problems, for_model = self._validate(conv, ctx)
        before = {"count": len(problems), "for_model": len(for_model), "codes": self._codes,
                  "messages": problems[:20]}  # fmt: skip
        meta["violations_before_repair"] = before
        await self.step("check", "done", f"{len(problems)} issues")

        rounds = get_settings().LLM_PLANNER_REPAIR_ROUNDS
        for rnd in range(1, rounds + 1):
            if not for_model:
                break  # nothing the model fixes better than the code
            await self.step(f"repair_{rnd}", "running", f"{len(for_model)} issues")
            meta["repair_rounds"] = rnd
            user = (
                text
                + "\n\nYour previous plan:\n"
                + week_plan.model_dump_json()
                + "\n\nProblems to fix:\n"
                + "\n".join(f"- {p}" for p in for_model[:40])
            )
            log = {"goal": goal, "week": week_index, "problems": for_model[:40]}
            fix = await self._call("planner_repair", user, WeekPlan, calls, log)
            if fix.value is None:
                await self.step(f"repair_{rnd}", "failed", fix.error)
                break
            new_conv = convert(fix.value, ctx, rctx, run.modifier)
            new_problems, new_for_model = self._validate(new_conv, ctx)
            if new_conv.problems and not conv.problems:
                await self.step(
                    f"repair_{rnd}", "done", "the fix lost a session; kept the earlier plan"
                )
                continue
            week_plan, conv = fix.value, new_conv
            problems, for_model = new_problems, new_for_model
            await self.step(f"repair_{rnd}", "done", f"{len(for_model)} issues left")
        meta["violations_after_model"] = {"count": len(problems), "for_model": len(for_model)}
        meta["model_fixed"] = max(0, before["for_model"] - len(for_model))

        titles = {i: " ".join(filter(None, [m.get("title"), m.get("focus")]))
                  for i, m in conv.sessions.items()}  # fmt: skip
        repair = Repair(ctx=ctx, run=run, titles=titles)
        meta["code_fixed"] = 0
        if problems:
            if conv.problems:
                await self.step("fix", "failed", conv.problems[0])
                return self._fallback(ctx, meta, conv.problems[0], started)
            await self.step("fix", "running", f"{len(problems)} issues")
            conv.draft = repair.repair(conv.draft)
            meta["deterministic_repairs"] = list(repair.actions)
            left, _ = self._validate(conv, ctx)
            meta["code_fixed"] = len(problems) - len(left) if not left else 0
            problems = left
            await self.step("fix", "done" if not problems else "failed",
                            f"{len(repair.actions)} changes")  # fmt: skip
            if problems:
                return self._fallback(ctx, meta, "violations remained after repair: "
                                      + "; ".join(problems[:3]), started)  # fmt: skip

        # loads, targets and ladder state from the logs; texts; swap options
        conv.draft = apply_progression(conv.draft, ctx, rctx, run._break_load_steps())
        filler = Repair(ctx=ctx, run=run, titles=titles)
        filled = filler.fill_time(conv.draft)
        if validate_plan(filled, ctx.rules, ctx.catalogue):
            filler.actions = ["skipped: the filled plan failed a check"]  # soft rule: never fatal
        else:
            conv.draft = filled
        meta["time_fill"] = list(filler.actions)
        meta["session_minutes"] = [s.estimated_min for s in conv.draft.sessions]
        conv.draft = with_candidates(conv.draft, repair)
        conv = safe_texts(conv, ctx)
        meta["texts_replaced"] = conv.texts_replaced
        final = validate_plan(conv.draft, ctx.rules, ctx.catalogue)
        if final:
            return self._fallback(ctx, meta, "the final plan failed a check: "
                                  + "; ".join(str(v) for v in final[:3]), started)  # fmt: skip
        if ctx.setup_id is None:
            conv.draft.warnings.insert(0, PlanWarning(code="no_active_setup"))
        meta["week_note"] = conv.week_note
        meta["total_ms"] = int((time.monotonic() - started) * 1000)
        return WeekResult(draft=conv.draft, meta=meta, notes=conv.notes, sessions=conv.sessions)

    def _fallback(self, ctx: PlanContext, meta: dict, reason: str, started: float) -> WeekResult:
        """The RulePlanner plans the week; the reason is kept for the job and the report."""
        from app.plans.service import generate  # validated RulePlanner plan

        draft = generate(ctx)  # may raise PlanRejected / PlanInvalid like a normal generate
        meta["planner"] = "rule_fallback"
        meta["fallback_reason"] = reason[:500]
        meta["total_ms"] = int((time.monotonic() - started) * 1000)
        return WeekResult(draft=draft, meta=meta, fallback=True)


def meta_json(meta: dict) -> dict:
    """JSON-safe copy for the database."""
    return json.loads(json.dumps(meta, default=str))


__all__ = ["LLMPlanner", "OutlineResult", "PlanRejected", "RulePlanner", "WeekResult"]
