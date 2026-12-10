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
