# Evaluation Dataset Schema (Phase 0)

Per [build-plan.md](../build-plan.md) §15, populate `eval/questions.jsonl` with **150–300** JSONL records before implementing advanced layers.

Each line is one JSON object:

```json
{
  "question": "Who invented the telephone?",
  "expected_article": "Telephone",
  "expected_answer": "Alexander Graham Bell",
  "category": "factoid",
  "expected_language": "en",
  "expected_script": "Latin",
  "expected_romanized": false,
  "expected_mixed": false,
  "should_abstain": false
}
```

## Required fields

- `question` (string): user input text
- `expected_article` (string | null): expected retrieved title (or `null` for non-retrieval turns)
- `expected_answer` (string | null): phrase/fact that must appear in the reply (or `null` if abstention expected)
- `category` (string): `factoid`, `live_data`, `maths`, `pragmatic`, `memory`, `creative`, `language_id`

## Optional language-ID evaluation fields

- `expected_language`: `en`, `hi`, `gu`, `mixed`, `und`, ...
- `expected_script`: `Latin`, `Devanagari`, `Gujarati`, `Mixed`, ...
- `expected_romanized`: boolean
- `expected_mixed`: boolean
- `should_abstain`: boolean
