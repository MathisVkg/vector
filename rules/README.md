# rules

Versioned YAML rule sets for the planner, converted from `docs/training-rules-v0.1.md`.

- One folder per version: `v<major>.<minor>/` (e.g. `v0.1/` holds version `0.1.0`).
- One file per topic; comments give the spec section for each value.
- Every file carries the same `version`, matching the folder.
- The backend loads and cross-checks the folder at startup (`app/rules/`) and refuses to start if anything is invalid. Plans store the version and the SHA-256 content hash.
