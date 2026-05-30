# Persona Style Extraction Material Evaluation

## Scope

This evaluation uses the two supplied transcript files without committing their original contents into the repository:

- `人设对话场景.md`
- `人设对话场景2(1).md`

Target persona: `贱笑`.

The evaluation covers deterministic transcript parsing, source-risk classification, one real cloud-model distillation run against a temporary database copy, and regression tests for accepted-only daily-persona persistence.

## Deterministic Baseline

| Metric | Result |
| --- | ---: |
| Scenes | 66 |
| Parsed dialogue turns | 511 |
| Target-person turns, including co-speech | 254 |
| Other-role turns | 257 |
| Trigger-response pairs | 212 |
| Natural target interactions | 198 |
| Camera-facing expressions | 42 |
| Commercial reads or product expressions | 15 |
| Co-speech lines | 9 |
| Serious scenes | 3 |
| Suspected transcript-noise lines | 1 |

The checked-in expectation file is `data/evals/persona_training_material_expectations.json`. It intentionally stores minimum thresholds rather than exact values, so harmless parser refinements do not create brittle failures.

## Real Model Review

The configured cloud model produced a review-ready two-layer draft in a temporary database copy.

### What Worked

- The public-persona summary stayed grounded in observable public-video behavior.
- The draft preserved fast reactions, joke-catching, exaggerated expression, audience interaction, curiosity toward novel experiences, and serious-scene tone switching.
- Product facts and commercial copy were excluded from long-term persona conclusions.
- Three daily-persona inferences were emitted as `pending` candidates with evidence, reason, confidence, and risk notes.
- The candidates correctly warned that couple dialogue, editing, and performance may exaggerate private personality.

### Issue Found And Fixed

The model-generated source-treatment counters were not reliable enough. For example, the cloud draft reported zero co-speech lines while deterministic parsing found nine.

The backend now calculates source-treatment metrics before synthesis, injects them into the prompt, and overrides model-estimated counters after generation. The model remains responsible for interpretation; deterministic code owns countable facts.

## Current Quality Judgment

The upgraded Skill is suitable for the first human-audited persona generation flow:

- Public creator persona can enter the default review draft.
- Private daily-persona inference remains opt-in.
- Pending or ignored candidates do not enter chat context.
- Commercial reads, other speakers, co-speech, serious scenes, and transcript noise are visible as separate source-treatment categories.

It is not yet sufficient for automatic no-review persona training. The strongest remaining risk is over-inferring private personality from scripted public content.

## Recommended Next Improvements

1. Bind each public-persona item and daily-persona candidate to source chunk IDs, so the review page can open exact evidence instead of summary text only.
2. Add user controls for marking chunks as `natural interaction`, `scripted performance`, `commercial read`, or `exclude`, then feed those confirmations into future distillation runs.
3. Build a reply benchmark from representative situations: partner teasing, friend banter, public interaction, novel experience, serious history scene, and ad-contaminated input.
4. Compare chat replies before and after accepted daily-persona traits to ensure opt-in enhancements improve similarity without making every response theatrical.
5. During global consolidation, preserve the same accepted-only boundary for daily-persona candidates.

## Verification Commands

```powershell
python scripts\evaluate_persona_training_material.py --target "贱笑" --file "<first-material>" --file "<second-material>" --expectations data\evals\persona_training_material_expectations.json
python -m unittest tests.test_v1_flow tests.test_v13_life_tree_rag
python scripts\smoke.py
cd frontend
npm.cmd run lint
npm.cmd test
npm.cmd run build
```
