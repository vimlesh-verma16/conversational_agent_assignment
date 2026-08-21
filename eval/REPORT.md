# Evaluation Report

- Model: `qwen2.5-coder:7b`
- Conversations: 16
- Turns: 49

## Accuracy

- **Per-turn accuracy:** 0.755 (37/49)
- **Full-conversation accuracy:** 0.438 (7/16)
- **Baseline zero-shot per-turn (answerable turns):** 0.413 (19/46)
- **Delta (system − baseline):** 0.342

## Category breakdown

| Category | Accuracy | Correct | Total |
|----------|----------|---------|-------|
| ambiguous | 1.000 | 1 | 1 |
| correction | 0.500 | 2 | 4 |
| first_turn | 0.933 | 14 | 15 |
| follow_up | 0.609 | 14 | 23 |
| topic_change | 1.000 | 4 | 4 |
| unanswerable | 1.000 | 2 | 2 |

## Latency & tokens

- Latency p50: 34870 ms
- Latency p95: 79474 ms
- Prompt tokens / turn (mean): 874.1
- Completion tokens / turn (mean): 46.3

## Failure analysis

Pick three representative failures after a real run; diagnose root cause and next fix.

### Failure 1: `conv_01_yield_followup`
- User: Now break that down by crop
- Category: follow_up
- Reason: result mismatch (gold_rows=6 got_rows=6)
- Status: ok
- Message: Returned 6 row(s).
- Generated SQL: `SELECT AVG(cc.actual_yield) AS avg_yield, cc.crop FROM crop_cycle AS cc JOIN plot AS p ON p.id = cc.plot_id WHERE p.district = 'Dharwad' AND cc.season = 'kharif' AND cc.actual_yield IS NOT NULL GROUP BY cc.crop LIMIT 500`
- Gold SQL: `SELECT cc.crop, AVG(cc.actual_yield) AS avg_yield FROM crop_cycle cc JOIN plot p ON p.id = cc.plot_id WHERE p.district = 'Dharwad' AND cc.season = 'kharif' AND cc.actual_yield IS NOT NULL GROUP BY cc.crop ORDER BY cc.crop`
- **Root cause (fill after inspection):** e.g. slot not carried / wrong column / join miss
- **Fix idea:** e.g. stronger few-shot, stricter slot merge, catalog hint

### Failure 2: `conv_02_correction`
- User: Only irrigated plots
- Category: follow_up
- Reason: result mismatch (gold_rows=1 got_rows=359)
- Status: ok
- Message: Returned 359 row(s).
- Generated SQL: `SELECT p.id AS plot_id, p.district, p.area_hectares, p.soil_type, p.irrigation_type FROM plot AS p WHERE p.irrigation_type <> 'rainfed' LIMIT 500`
- Gold SQL: `SELECT AVG(cc.actual_yield) AS avg_yield FROM crop_cycle cc JOIN plot p ON p.id = cc.plot_id WHERE p.district = 'Mandya' AND cc.crop = 'paddy' AND cc.season = 'rabi' AND p.irrigation_type <> 'rainfed' AND cc.actual_yield IS NOT NULL`
- **Root cause (fill after inspection):** e.g. slot not carried / wrong column / join miss
- **Fix idea:** e.g. stronger few-shot, stricter slot merge, catalog hint

### Failure 3: `conv_06_sensors`
- User: What about temperature instead?
- Category: follow_up
- Reason: result mismatch (gold_rows=1 got_rows=1)
- Status: ok
- Message: Returned 1 row(s).
- Generated SQL: `SELECT AVG(sr.value) AS avg_temperature FROM sensor_reading AS sr JOIN plot AS p ON p.id = sr.plot_id WHERE sr.reading_type = 'temperature' LIMIT 500`
- Gold SQL: `SELECT AVG(sr.value) AS avg_temperature FROM sensor_reading sr JOIN plot p ON p.id = sr.plot_id WHERE sr.reading_type = 'temperature' AND p.irrigation_type = 'drip'`
- **Root cause (fill after inspection):** e.g. slot not carried / wrong column / join miss
- **Fix idea:** e.g. stronger few-shot, stricter slot merge, catalog hint

## Notes

- Execution accuracy compares result sets (order/alias insensitive), not SQL strings.
- Baseline is the same local model with zero-shot prompting and no conversation state, few-shots, or repair loop.
- Gold SQL for the evaluation set was authored manually against the schema/data pack (disclose any frontier-model assistance used offline here if applicable).
