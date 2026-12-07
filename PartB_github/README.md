# Part B: Versioned Prompt Registry for Payment Investigations

PCAM ZG516 Applied Generative AI, Assignment 2, Part B (individual). Lavanya Chandrashekar, BITS ID 2025PAML615.

Four prompts turn a free-text payment-investigation request into a validated case and a client reply:

```
request text -> case_extractor -> case_classifier -> rule_validator -> response_drafter -> e-mail + internal note
                (fields, masking)   (type, priority,    (rules R1-R8,      (no tipping-off,
                                     routing, R3/R7)     decision, SLA)     no unmasked data)
```

The report is `report.pdf` (source: `docs/report_partB.md`).

## Setup

All three models run locally in Ollama (open-weight only; no API key is needed).

```
python -m venv .venv
.venv\Scripts\activate              (Windows)   |   source .venv/bin/activate   (macOS/Linux)
pip install -r requirements.txt
ollama pull qwen3:4b
ollama pull deepseek-r1:7b
ollama pull gpt-oss:20b
set PYTHONPATH=.                    (Windows)   |   export PYTHONPATH=.         (macOS/Linux)
```

## Reproduce the evaluation (one command per model)

```
python eval/evaluate.py --model qwen3-4b
python eval/evaluate.py --model deepseek-r1-7b
python eval/evaluate.py --model gpt-oss-20b
python eval/evaluate.py --model qwen3-4b --prompts case_classifier --prompt-version case_classifier=1.0.0
```

The last command evaluates the older classifier version (1.0.0) for the version comparison; by default the latest
version of each prompt is used (case_classifier 1.1.0). Temperature 0 (0.2 for the drafter), top_p 1, seed 7.
On Windows, `RUN_PARTB.bat` pulls the models and runs all four commands.

Per-case logs are written to `eval/results/<model>/<prompt>@<version>.jsonl` and a summary row per run to
`eval/results/summary.csv`. `python tools/report_tables.py` rebuilds every number in the report from those logs
(no model calls), and `python token_count.py` prints the token count per prompt (Qwen3 tokenizer).

Hardware used for the reported results: Windows laptop, Intel Core i7-1255U, 16 GB RAM, Intel Iris Xe graphics,
no discrete GPU (CPU inference). Models, quantisation and parameters are in `models/config.yaml`.

## Layout

| Path | Purpose |
|---|---|
| registry/prompts/*.yaml | 4 prompts (5 entries: case_classifier has 1.0.0 and 1.1.0) with full metadata |
| registry/registry.py | `Registry().get(id, version, model)`, `.list()`, `.versions()`, `entry.render(**vars)` |
| schemas/investigation.py | Pydantic v2 input/output models and business-rule validators R1-R8 |
| data/golden_set.jsonl | 24 labelled cases (7 edge/adversarial) |
| data/DATA_STATEMENT.md | data handling statement |
| eval/evaluate.py, eval/metrics.py | harness and metrics; results in eval/results/ |
| models/config.yaml | provider, model names, quantisation, hardware, prices |
| token_count.py | token count per prompt (>= 4,000 total, none < 500) |
| tools/build_golden.py | builds and schema-checks the golden set |
| tools/report_tables.py | recomputes the report tables from eval/results/ |

## Declaration of AI-assistant use

I used Claude (Anthropic) as an assistant for this part. It wrote the code and drafted the case study, business
rules R1-R8, golden-set cases and labels, prompts and report text, based on the payment-investigation domain I work
in. I chose the use case, ran every model on my own laptop and checked the results. Claude was not used as a model in
any reported result; all reported results come from the three open-weight models above.
