# Campaign planner

Run from the repository root with Python 3.10 or newer. Only the standard library is required. Keep the provided dataset in place.

```powershell
python code/main.py
python code/evaluation/main.py
python code/evaluation/test_checks.py
```

The first command writes output.csv and code/evaluation/traces.jsonl. The second verifies the saved run and writes evaluation.md and usage_report.md in code/evaluation. The third tests the auditor against deliberately corrupted copies of a sample plan.

## API and decisions

Call plan(Archive(), request) in main.py with one CSV row as a dictionary. Reuse the Archive for batch processing. The result is a pair containing the structured output and its trace.

- records.py indexes read-only SQLite records, retrieves the campaign brief and filters dates. Explicit reference deliveries can also come from peer scopes.
- creative.py contains catalog annotations based on inspection of supplied assets and copy. It matches placement rules and reports playback bounds. These annotations are specific to this archive. No online model or runtime media decoder is required.
- main.py uses qualifying counts, secondary denominators, signed limits and remaining capacity. It ranks divisible placements by yield or net contribution per dollar. Fixed bookings use whole projected outcomes. bookings.py enumerates overlapping media options.
- tests_plan.py groups arm deliveries, checks assignment notes and prices future experiments separately from rollout spending.
- The evaluator compares sample splits, reopens source evidence and checks persisted decisions. Some rules share the planner's retrieval and scoring logic. Automated passes cannot establish the correctness of every interpretation.

The planner uses deterministic rules for the supplied request formats. New wording, languages, assets or booking structures may need new rules. No model prompts, API keys or external configuration are used.
