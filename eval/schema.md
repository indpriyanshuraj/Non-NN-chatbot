# Evaluation Dataset Schema (Phase 0)

Per [build-plan.md](../build-plan.md) §15, `eval/questions.jsonl` contains **150–300** JSONL records covering factoid, live data, maths, definition, place, comparison, pragmatic, memory, creative, procedural, social, adversarial/abstain, and language/script identification.

Each line is one JSON object:

```json
{
  "question": "Who invented the telephone?",
  "expected_article": "Telephone",
  "expected_answer": "Alexander Graham Bell",
  "category": "factoid",
  "expected_route_class": "factoid",
  "expected_language": "en",
  "expected_script": "Latin",
  "expected_romanized": false,
  "expected_mixed": false,
  "should_abstain": false
}
```

## Fields

- `question` (string, required): user input text
- `category` (string, required): `factoid`, `definition`, `live_data`, `maths`, `place`, `comparison`, `pragmatic`, `memory`, `creative`, `procedural`, `social`, `abstain`, `language_id`
- `expected_article` (string | null): expected retrieved Wikipedia title
- `expected_answer` (string | null): phrase/fact that must appear in the answer
- `expected_route_class` (string, optional): expected router class (`factoid`, `live_data`, `computation`, `memory`, etc.)
- `setup_turns` (array of strings, optional): preceding user turns run in the same session before `question` (for multi-turn memory, repair, and coreference checks)
- `expected_language` (string, optional): `en`, `hi`, `gu`, `bn`, `ta`, `te`, `mixed`, `und`, etc.
- `expected_script` (string, optional): `Latin`, `Devanagari`, `Gujarati`, `Bengali`, `Tamil`, `Telugu`, `Arabic`, `Cyrillic`, `Mixed`, etc.
- `expected_romanized` (boolean, optional): whether input is Latin-script non-English text
- `expected_mixed` (boolean, optional): whether input mixes two or more languages/scripts
- `expected_supported` (boolean, optional): whether input language is supported by the initial English/Hindi/Gujarati detector
- `should_abstain` (boolean, optional): whether the assistant should abstain (`confidence < 0.4`)

## Commands

```bash
# Run Phase 0 baseline and export report + 30-item human fluency template
python3 eval/run_eval.py \
  --dataset eval/questions.jsonl \
  --save-report eval/baseline_phase0.json \
  --fluency-md eval/fluency_review.md

# Compare a later milestone against the Phase 0 baseline
python3 eval/run_eval.py --compare eval/baseline_phase0.json
```
