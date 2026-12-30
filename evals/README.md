# Agent behavioral evaluations

Synthetic evaluation scenarios verifying that an AI agent using `SKILL.md` enforces the skill's anti-trap verification rules, GEDCOM-first discipline, DNA triangulation rules, crowdsourcing reconciliation, and living-person privacy isolation.

All scenarios across `evals/scenarios.json`, `evals/trap_scenarios.json`, and `evals/trigger_matrix.json` use strictly fictional people and settlements.

- `evals/scenarios.json` - end-to-end research, GEDCOM, DNA, crowdsourcing, and privacy workflows.
- `evals/trap_scenarios.json` - anti-trap regression checks (homonyms, calendar offsets, role-coverage misses, independence groups).
- `evals/trigger_matrix.json` - positive/negative skill routing triggers and expected local CLI tools.

## How to run

1. **Automated structural validation** runs in `pytest` (`tests/test_evals_and_hygiene.py`), checking that every scenario has required rubric fields, valid references to existing `references/` and `scripts/` files, and zero forbidden personal-data patterns.
2. **Live agent evals:** Feed each scenario's `prompt` + `synthetic_context` to a fresh agent session with this skill loaded, then grade the agent's actions and response against `must_do` and `must_not_do`.
