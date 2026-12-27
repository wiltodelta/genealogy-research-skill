# Human Review Cards

When automation reaches a real judgment call — an ambiguous homonym, a `[?]` paleography reading, a DNA hypothesis fork, or a historical photo restoration — present a compact, decision-ready **Human Review Card** instead of silently guessing.

## Template

```markdown
### Review Card: [Homonym | Paleography | DNA Fork | Photo QA] - @I...@ (Name)
- **Question:** One clear sentence naming the exact decision needed.
- **Evidence For Option A:** Citation(s), verbatim text / LLR bits / cM / scan crop path.
- **Evidence For Option B (or Keep Separate):** Citation(s), conflicting fact(s), or runner-up margin.
- **Blast Radius:** Number of downstream/ancestor nodes affected (`gedcom_tool.py check`).
- **Recommended Action:** What the agent recommends and what happens if approved vs. deferred.
```

## When a Review Card Is Mandatory

1. `scripts/match_score.py rank` returns `ambiguous-homonym`.
2. Two-pass VLM transcription leaves a `[?]` on a surname, patronymic, or date digit.
3. `scripts/dna_triangulate.py banyan` produces two competing hypotheses within Bayes Factor `< 3.0`.
4. `scripts/restore_photos.py` finishes Pass 1/Pass 2 restoration before `promote` into the published atlas.
5. `scripts/gedcom_tool.py check` identifies a `weak` link with blast radius `>= 4` ancestors.
