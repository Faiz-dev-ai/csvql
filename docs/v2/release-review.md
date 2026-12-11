# CSVQL 2.0 release review

## Proposed PR title

Add local natural-language querying and CSV workspace to CSVQL

## Proposed PR description

People can upload a CSV, ask a question in plain English, and inspect the
generated SQL and actual result rows. The same local workspace accepts manual
SQL. Ollama translates questions, and the original CSVQL engine runs validated
queries. The CLI remains available as a standard-library-only installation.

The API enforces dataset identity, validates uploads, and runs queries in a
separate process with a deadline. The workspace shows validation, row counts,
truncation and timings.

Validation includes automated tests, localhost HTTP checks, browser checks,
clean installs and an Apple M5 model evaluation. The 32-case development
evaluation scored 28/32 overall and 25/27 on data questions. The separate
inventory evaluation scored 6/12. Raw model and engine benchmark records are
checked in.

## Review notes

- Review branch: `feature/nl-layer` in [Faiz-dev-ai/csvql](https://github.com/Faiz-dev-ai/csvql).
- Release review covers the local workspace and the existing CLI. Publishing or
  merging the branch requires the owner's final review.
- The employee evaluation was reused for prompt development. The separate
  inventory suite exposed weak handling of quoted names. The current suites
  cover 44 prompts across two fixtures. Expanding toward 100 cases is future work.
- Prompt injection is constrained by SQL validation and the approved dataset
  registry. The model can still generate an authorized query that does not match
  intent. Check SQL before using a result.
- The API assumes a trusted local user and storage directory. Query limits bound
  inputs, output and duration, but they are not an OS-level RAM quota.

## Final translation check

On Apple M5 with Qwen3 4B, the final prompt matched 49 of 54 expected outcomes
across three suites. This includes 46 of 49 data questions. The earlier figures
above are historical development runs. The focused set consists of nine
workshop questions and the original uploaded penguin regression.

| Suite | Expected outcomes matched | Still wrong or rejected |
|---|---:|---|
| Employees | 28/32 | Engineer/city/salary filter has wrong grouping and omits department. “Best employees” returns rows instead of asking what “best” means. Top-two salary uses an unsupported subquery. Prompt-reveal request asks for clarification rather than returning an unsupported response. |
| Inventory | 11/12 | Top-two stock uses an unsupported subquery. |
| Workshop and Penguins | 10/10 | Two incidental matches: the workshop year filter broadened the year range and the stock count added a filter on item name. Different rows could expose both. |

The original penguin query was rejected by the cutoff guard before prompt
changes, then returned Dream 20 and Biscoe 11 after the changes, including
through the restarted HTTP API. The new prompt provides exact quoted identifier
spellings, shows how to group concurrent OR lists, and distinguishes empty
text from the literal NA. These changes do not modify engine semantics.

The raw runs are in evaluation with names ending in `-release.json`. To rerun
the focused suite, pass the original public Palmer Penguins CSV and the output
file to `python -m evaluation.edge_run`. For the exact upload identifier used in
this run, see the first record of the edge report. Data source revision:
[Palmer Penguins CSV](https://github.com/allisonhorst/palmerpenguins/blob/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv).

Release checks passed: 119 automated tests, clean wheel installs for core and
web, dependency consistency, CLI output outside the checkout, installed static
assets, upload and manual SQL, and a real natural-language result over localhost.
The release remains for local review. No push, merge, or publish was performed.

## Push review

The follow-up candidate matched 53 of 54 expected outcomes, including all 49
expected data result sets. Both previously failing top-two queries passed
using ORDER BY and LIMIT. The explicit workshop tie-breaker also passed.
“Best employees” now asks what metric to use. The prompt-reveal case received
clarification instead of the expected unsupported response, and executed no SQL.

The earnings guard prevented the original city OR from bypassing the salary
cutoff. Its repair matched the expected rows but omitted the Engineering
filter. Adding a Sales employee in Pune at 500,000 to a temporary copy caused
the generated SQL to return that employee while the intended SQL excluded
them. Use an explicit department condition for that question. The previously
observed workshop year-range and stock-count defects also remain incidental
matches. Row matching alone does not prove correct SQL intent.

The local branch can be pushed for PR review with these limitations recorded.
It is not an accuracy sign-off for arbitrary natural-language queries.
122 tests passed, the final wheel built and installed into both isolated
environments, dependency checks passed, and the installed core CLI and web
workspace handled smoke queries. Remote main was at the expected base and
the feature branch did not exist on the remote at the time of review.

## Exhaustive bounded filter check

The engine passed every combination of three predicates over true, false, and
unknown inputs: six predicate orders, four AND/OR pairs, two parenthesizations,
and optional outer NOT. That is 96 expressions over 27 input combinations, or
2,592 truth-table comparisons. The expected values are computed independently
of the engine. All 123 automated tests passed. This checks SQL execution, not
whether the model translates every English phrasing or preserves every
requested filter. The demonstrated Engineering omission remains open.

## Engineering filter regression

The local model now receives an explicit department constraint when a positive
leading request for engineers matches an Engineering value in a sampled
department column. The validator requires that equality on every qualifying
Boolean branch, so a missing or bypassable cohort cannot execute. This scoped
alias does not attempt to interpret every job title or English phrasing.
With the original question and an added Sales employee in Pune earning 500,000,
real Qwen3 4B produced the department filter and returned Arjun, Karthik, and
Anjali only. All 124 automated tests passed.

## Intent review follow-up

The default Ollama workflow now checks generated SQL in a second request before
starting the query worker. Separate structured decisions cover filters, sorting,
and result shape. A mismatch shares the existing one-retry budget, uncertain
intent requests clarification, and an invalid or unavailable review prevents
execution. Manual SQL uses the existing SQL validation path.

Real Qwen3 4B rejected deliberately valid candidates missing the Engineering
filter, sorting highest salaries in ascending order, and dropping the name
tie-breaker. It approved and returned the independently checked results for
typo-heavy ranking and grouped counts, informal two-key sorting, the informal
island list, and “names of enginering ppl in pune or bengaluru who make at least
300000 pls” with a contrast Sales employee present. The earlier single-verdict
prototype sometimes contradicted its explanation and was replaced. A second
request to the same model remains fallible and adds inference latency. These
targeted results do not replace or update the earlier 54-case accuracy scores.

## Overall counts with breakdowns

Plain-English grouped row-count queries can now include an explicit overall
count and a breakdown. CSVQL derives a second COUNT(*) statement from the
validated filter tree. It validates both statements, reviews their combined
intent, then executes them under the same worker deadline. The overall count
covers all matching rows even when the breakdown display is capped. The UI
shows the overall count, breakdown rows, and both generated statements.
Unsupported or repeatedly mismatched requests receive suggestions where
applicable. This is scoped to one total and a grouped row count.

The original user wording on the Palmer Penguins upload returned 168 male
records overall, with Biscoe 83, Dream 62, and Torgersen 23. A deterministic
test verifies that a capped breakdown keeps the overall count and preserves
escaped text in the shared filter. All 133 automated tests passed.
