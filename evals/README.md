# Agent behavioral evaluations

Synthetic evaluation scenarios verifying that an AI agent using `SKILL.md` enforces the skill's anti-trap verification rules, GEDCOM-first discipline, DNA triangulation rules, crowdsourcing reconciliation, and living-person privacy isolation.

All scenarios in `evals/scenarios.json` use strictly fictional people and settlements.

## How to run

1. **Automated structural validation** runs in `pytest` (`tests/test_evals_and_hygiene.py`), checking that every scenario has required rubric fields, valid references to existing `references/` and `scripts/` files, and zero forbidden personal-data patterns.
2. **Live agent evals:** Feed each scenario's `prompt` + `synthetic_context` to a fresh agent session with this skill loaded, then grade the agent's actions and response against `must_do` and `must_not_do`.
