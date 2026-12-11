# CSVQL 2.0 technical walkthrough

A request identifies one approved dataset. CSVQL samples the file for exact
headers, examples and advisory types. For natural language, the translator sends
the grammar and a JSON representation of the question and schema to a local
model. Its response must match one of three outcomes: SQL, unsupported, or
clarification. Only the engine produces rows.

The lexer identifies keywords, names, literals and punctuation. The
recursive-descent parser builds a query dictionary containing expression and
aggregate nodes. Its methods give NOT higher precedence than AND and OR.
Parsing must reach EOF after one optional semicolon. The service then checks
the exact FROM identifier and all referenced columns, including WHERE branches
that might never run. Its analytical checks demand GROUP BY for plain selected
columns alongside aggregates. Numeric aggregate checks on participating rows
preserve valid filters over mixed data.

The worker revalidates the query, opens the approved file, and streams input
through filtering, optional aggregation, sorting, projection, and LIMIT. A
streaming projection retains the current row. Grouping retains state per group
and sorting retains rows and keys. The parent limits simultaneous queries and
kills and reaps a worker that exceeds its deadline. Byte and row limits bound
inputs and returned results. A separate limit for groups and sort rows controls
buffered work. Decimal aggregates serialize as strings to retain precision.

FastAPI handles HTTP requests, Pydantic validates payloads, and the browser uses
ordinary HTML, CSS and JavaScript. Dataset uploads are validated before they are
published under unique names. A generated dataset identifier never becomes a
client-controlled filesystem path. Browser output uses text nodes and a
restrictive content security policy.

## Interview prompts

| Prompt | What to explain |
|---|---|
| Why implement a lexer and parser? | The lexer normalizes keywords and preserves quoted values. Recursive descent makes grammar and precedence explicit. EOF checks enforce a single complete statement. |
| What does the AST represent? | Immutable comparisons, Boolean operators, negation, aggregates and order terms describe parsed meaning independently of the SQL string. |
| What does streaming buy you? | Simple scans do not accumulate results. A sort may buffer the qualifying rows even with LIMIT. Grouping retains one accumulator set per group. |
| How are comparisons and missing values handled? | Decimal comparisons preserve precision. Missing or invalid numeric cells yield unknown. WHERE retains only true rows. |
| What does the LLM do? | It translates a schema-aware question to candidate SQL or asks for clarification. A structured output format improves consistency. |
| Where is the security boundary? | The server controls the dataset mapping. The lexer, parser and semantic validator authorize a single read query. Prompt text does not grant capabilities. |
| How is execution bounded? | File and output caps restrict data volume, sort and group caps bound buffered state, and a separate process can actually be killed on timeout. |
| How do you evaluate accuracy? | Compare actual and expected rows, preserving order for ranking questions. Log syntax and validation separately from correctness. |
| What trade-off did you measure? | The local model took about a second on the development cases, much longer than the tiny CSV scan. The worker adds process overhead in exchange for isolation. |

## Résumé bullets

- Built a local natural-language-to-SQL workflow for a custom Python CSV engine using Ollama, FastAPI and a browser workspace with dataset uploads and query timings.
- Reused a handwritten lexer and recursive-descent parser to validate single-dataset SQL, and isolated execution with deadlines and input, output, grouping and sorting limits.
- Evaluated the local model against 32 hand-checked prompts and measured 25 correct results on 27 data questions in a development evaluation.
