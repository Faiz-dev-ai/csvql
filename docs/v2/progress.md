# CSVQL 2.0 execution record

## Current phase

Phase 0 complete; Phase 1 next. Release is not complete.

## Baseline — 2026-12-10

- Repository: https://github.com/Faiz-dev-ai/csvql.git
- Starting revision: `170358a`; starting branch: `main`.
- Development branch: `feature/nl-layer`.
- Existing untracked empty file `=` preserved; ignored local artifacts preserved.
- `python3 -m unittest discover -s tests -v`: 82 tests passed (0.486s).
- Benchmark: `python3 benchmarks/benchmark.py --rows 10000 100000 500000`.
  Raw current measurements: `benchmarks/v2-baseline.json`. Single run per case,
  warm filesystem cache possible; no statistical performance claim.
- 500,000-row streaming scan: 0.480068s, peak RSS 22,265,856 bytes.
- Python 3.11.15, macOS 27.2.1 arm64.

## Architecture and compatibility assessment

The dependency-free lexer produces tokens; recursive-descent parsing produces
a query dictionary containing immutable expression/aggregate/order nodes.
The executor uses `csv.DictReader`, lazy filtering and projection. Analytics
retain bounded groups or sort rows. CLI entry points share `csvql.cli.main`.
Packaging uses setuptools and currently has no runtime dependencies.

The parser already requires EOF after one optional semicolon. Existing tests
cover trailing tokens, quoted identifiers, Boolean depth and numeric precision.
Semantic rules live in `analytics.validate_query`; WHERE column discovery is
in `ast.referenced_columns`. These should be reused rather than duplicated.

The CLI treats FROM as descriptive; the new service must enforce exact selected
dataset identity without changing CLI compatibility. Missing cells are None,
empty cells are strings, numeric predicates use Decimal, and numeric aggregates
reject nonempty text. Sampled schema types must not override these semantics.
Sorting/grouping scan before LIMIT, so the service needs an independently
terminable worker and explicit input/output limits, not just an added LIMIT.

## Files and decisions

Created this record and `benchmarks/v2-baseline.json`. No engine changes.
Retain the existing engine, packaging layout and CLI behavior. Add modular
schema/translation/service packages and optional web dependencies in sequence.

## Known issues and remaining work

Ollama executable and local `qwen3:4b` manifest exist; localhost service was
unavailable during initial inspection. No model downloaded. Real inference
remains unverified. Phases 1–9 remain; final release needs all acceptance checks.

## Phase 1 — complete

Added `csvql/nl/schema.py`, package initializer and `tests/test_schema.py`.
Bounded sampling preserves exact names, reports advisory numeric/text/mixed/
unknown types and distinguishes empty from missing cells. Limits: 100 columns,
256-character headers, 100 sampled rows by default, three 120-character previews
per column, 10 MiB input. Header-only datasets are valid. Upload admission will
separately validate all rows; sampled metadata explicitly does not promise that.
Regression: 89 tests passed in 0.596s. Current phase: Phase 2.

## Phase 2 — complete

Added provider protocol, strict translation result parsing, explicit deterministic
fake translator, and grammar-aware prompting in `csvql/nl/translator.py`.
Questions/schema are JSON data separate from grammar instructions. This is not a
security guarantee: parsed SQL validation remains mandatory. Tests cover malformed,
duplicate-key and extra-output responses, clarification, and untrusted questions.
93 tests passed (0.473s). Ollama service started locally with required access;
no download performed. Current phase: Phase 3.

## Phase 3 — complete

Added `csvql/nl/validation.py` and rejection/semantics tests. Uses existing lexer,
parser and analytical validator; verifies WHERE branches and exact FROM identity.
Execution plans cap output at configured limit plus one for truncation detection.
No parser fix was needed. Sampled types do not reject valid filtered mixed-type
aggregations; actual numeric compatibility remains checked by the engine.
99 tests passed (0.559s). Prompt injection cannot grant extra dataset access or
operations; semantic faithfulness of otherwise valid SQL still needs evaluation.
Current phase: Phase 4.

## Phase 4 — complete

Added service and private subprocess worker with structured status, exact decimal
serialization, empty-result columns, measured timings and actual truncation.
Two-query admission cap; input/result bytes, groups, sort rows and wall-clock
execution are bounded. `subprocess.run(timeout=...)` kills and reaps timed-out
workers; generators close on every normal/error exit. Deadline includes process
startup and worker serialization. Aggregate/sort limits are counts, not RAM quotas.
106 tests passed (0.685s), including real subprocess timeout, byte/sort rejection,
no worker launch for unauthorized SQL, and exactly one repair attempt.
Current phase: Phase 5. No changes to the original engine.

## Phase 5

Added local Ollama integration, structured output, loopback-only transport and a
translation deadline. The first real request echoed its input and was rejected.
With a JSON schema constraint, qwen3:4b returned the correct top three employees
in 1.261 seconds end to end on Apple M5. 109 tests passed. Phase 6 follows.

## Phase 6

Added the optional FastAPI API, packaged employee fixture and HTTP tests. Uploads
use a bounded text/csv body and X-Filename, validate every row, then publish
under a unique ID. Tested all five endpoints over localhost, including a real
Ollama count and a query against an uploaded file. 113 tests passed with extras.
Phase 7 follows.

## Phase 7

Added a reproducible 32-case evaluator with hand-checked rows and ordered or
unordered comparisons. Initial qwen3:4b run scored 26/32 overall and 22/27
data questions. All four unsupported cases avoided execution. Failed cases
include dropped filters, incomplete GROUP BY and a refusal category mismatch.
The 500k-row raw-engine baseline and follow-up were 0.4801s and 0.4804s.
See evaluation/qwen3-4b-initial.json and benchmarks/v2-after.json.

### Prompt revision

Added generic clause examples and an explicit check for filtering, grouping,
and Boolean precedence. The same 32-case set improved to 28/32 overall and
25/27 data answers. This is a development evaluation, not a held-out estimate.
All four unsupported cases avoided execution. See evaluation/qwen3-4b.json.

## Phase 8

Added the responsive browser workspace with dataset selection, uploads, schema,
plain English and SQL modes, validation, results, SQL copy and timing metrics.
Chrome verified real natural-language results, manual SQL, uploads, empty
results, validation errors, clipboard copy, literal rendering of CSV markup,
and a 390-pixel mobile layout with no page overflow. Desktop and mobile
screenshots are in docs/v2/screenshots. Phase 9 follows.

## Phase 9

Added the setup, architecture, API, benchmark and limitation sections to the
README plus the technical walkthrough, interview prompts, résumé bullets and
proposed PR description. Built the 2.0.0 wheel and installed it in two fresh
environments outside the checkout. The core-only CLI counted eight rows with
FastAPI absent. The web install passed pip check and served the packaged
workspace, assets, demo fixture and isolated worker. All 113 tests pass with
extras. The original 82 engine tests pass within that suite.

The additional 12-case inventory evaluation scored 6/12 and expanded measured
coverage to 44 prompts. Five incorrect final candidates were syntactically
invalid, primarily because the model failed to quote exact headers. One
syntactically valid query omitted its filter. The known model limitation and the
pending expansion toward 100 cases are documented in the README and release
review. No merge or publish was performed. The pre-existing untracked empty
file remains in the checkout.

## Palmer Penguins follow-up

Two screenshots from a real upload exposed an unsupported AS alias in a
grouped count and a dropped NA exclusion in a numeric average. Added focused
prompt examples and repair feedback with the failed SQL. The one-retry budget
is shared across syntax and data errors. A nonnumeric aggregate is eligible
for retry only when the question explicitly requests excluding the reported
value. Manual SQL keeps strict numeric aggregation. The workspace distinguishes
execution errors from validation errors.

115 automated tests passed. The restarted localhost API answered 5 of 6 original
Penguins prompts correctly, including both reported failures. The ranking
question phrased as "with a recorded body mass" still omitted the NA filter.
Explicitly requesting exclusion of the literal NA produced the correct ranking,
as did manual SQL. This run used the original Palmer Penguins CSV at revision
8957207b78d6ccd1b4654a9dd9c9041b657478ab and local qwen3:4b. The prior employee
and inventory accuracy reports describe the earlier prompt and are not
measurements of this revision.

## Compound filter follow-up

The local model repaired unsupported IN but returned incorrect counts when it
dropped the cutoff or let one OR branch bypass it. Added targeted repair
feedback and a narrow check for explicit inclusive weight and price limits.
The guard requires the numeric predicate on every qualifying branch. It checks
the operator and value, and does not establish that the model chose the correct
column or fulfilled every other condition. Manual SQL is unaffected.
118 tests pass, including omission and OR-bypass rejection before execution.
The earlier accuracy figures do not measure this change.

## Final edge and packaging checks

Added a repeatable workshop/penguin suite and recorded the before/after runs.
The old prompt rejected all ten focused cases. The revised prompt matched all
ten expected row sets, with two incidental matches documented in release review.
Rechecked the employee (28/32) and inventory (11/12) suites. Known failures
remain in compound intent, ambiguous ranking criteria and model-generated
subqueries. 119 automated tests passed. Clean final wheel installs, dependency
checks, the core-only CLI, packaged assets, upload, manual SQL and the restarted
real-model HTTP penguin regression passed.

## Ranking and push review

Added top/bottom ranking instructions while preserving explicit secondary sorts.
The numeric guard now covers direct earnings phrases and punctuation after a
number. Qwen3 4B passed both top-two queries, the workshop tie-breaker, and the
ambiguous best-employees case. The final run matched 53/54 expected outcomes.
The compound employee result still omitted the Engineering predicate and failed
a contrast test with an added Sales employee. See release review. All 122
tests passed and final wheel and installed-app checks passed.
