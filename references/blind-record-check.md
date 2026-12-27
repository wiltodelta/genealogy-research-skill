# Blind Record Check Protocol

Before accepting any new archival hit, index row, or third-party tree match into the canonical GEDCOM, run a **Blind Record Check** to defeat confirmation bias and homonym conflation.

## 5-Step Verification Gate

1. **Extract independently first:** Read the new scan or record *without* filling missing words from the existing tree. Record verbatim spelling, age/year, locality, parents/spouse/witnesses, and estate/occupation.
2. **Require ≥2 non-trivial corroborating facts:** A matching surname + given name + approximate year is **never** sufficient on its own. Require at least two independent discriminating facts (e.g., spouse's maiden name, patronymic/parents' names, exact village/parish, house number, regiment, or witness/godparent FAN overlap).
3. **Score with `scripts/match_score.py rank` (ABE homonym guard):**
   - Pass all plausible same-name candidates from the same parish/district into `rank`.
   - Accept only when `decision == "accept"` (`best_llr >= 8.0` and runner-up margin `>= 3.0` bits).
   - If `decision == "ambiguous-homonym"`, **do not merge** — keep separate `@I...@` records and emit a Human Review Card (`references/review-cards.md`).
4. **Check `independence_group`:** Confirm the new record is genuinely independent of existing citations (not an index row, mirror, or derivative tree of a scan already cited).
5. **Log every rejected match:** Record false positives in `research_log.json` with `--status rejected-match --rejected-reason "..."` so neither the agent nor future sessions re-evaluate the same homonym.
