# vector

Self-hosted training planner: creates, plans and suggests workouts for a day, a week or a period, based on the user's goal, profile and the equipment available.

Code name: `vector`

## Principles

- **Hybrid design** – deterministic code builds and validates every plan; the LLM only translates (text → parameters, plan → explanation).
- **Nothing invented** – every exercise comes from the curated exercise database.
- **Always valid** – every plan passes the validator before it is shown; a template-based fallback exists for every LLM step.
- **Swappable planner** – `RulePlanner` first, `LLMPlanner` later behind the same interface.

## Docs

- [Architecture](docs/architecture.md) – stack, modules, data model, LLM roles, hardware
- [Training rules v0.1](docs/training-rules-v0.1.md) – templates, dosing, progression, validation (draft for review)
