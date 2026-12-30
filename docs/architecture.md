# Architecture

## Components

```mermaid
flowchart TD
    CLI[CLI] --> O[Orchestrator]
    O -->|1. fetch| F[Data Fetcher Agent]
    O -->|2. analyze| A[Analyzer Agent]
    O -->|3. advise| V[Advisor Agent]
    O -->|4. review, if needed| H[Human reviewer]
    O --> R[Advisory report]

    F & A & V --> T[Tool registry]
    T --> T1[load_client_data]
    T --> T2[fetch_crm_profile]
    T --> T3[analyze_finances]
    T --> T4[write_summary]

    F & A & V & O --> M[(Long-term memory)]
```

| Layer | Location | Responsibility |
|---|---|---|
| Entry point | `cli.py`, `rendering.py` | Arguments, output and exit codes |
| Wiring | `app.py` | The only place concrete classes are chosen |
| Coordination | `orchestrator.py`, `review.py` | Routing, failure handling and the human checkpoint |
| Agents | `agents/` | One job each; decide what to do when a tool fails |
| Tools | `tools/` | Access to files, APIs and computation |
| Analysis | `analysis/` | Pure functions with no I/O |
| Memory | `memory/` | Session state and SQLite history |

## Orchestration

The orchestrator does not follow a fixed list of steps. After each step, `next_step()` looks at the
session and picks what to do next:

| Session state | Next step |
|---|---|
| No client data | `fetch` |
| Data, but no analysis | `analyze` |
| Analysis, but no recommendations | `advise` |
| Undecided high-priority recommendations, not yet reviewed | `review` |
| Anything else | `done` |

A client with no high-priority findings therefore skips review. Each choice is logged with its
reason. If a step finishes without producing its result, the run stops instead of looping.

## Agents

| Agent | Allowed tools | Writes to the session | If something fails |
|---|---|---|---|
| Data Fetcher | `load_client_data`, `fetch_crm_profile` | Client, CRM profile, data issues | No client data: the run fails. No CRM: uses the cached profile, then continues without one |
| Analyzer | `analyze_finances` | Metrics, findings, skipped checks | A check that cannot run is listed as skipped |
| Advisor | `write_summary` | Recommendations, summary | LLM problem: uses a template summary |

Agents never call each other. They share a typed `SessionContext`, which is the short-term memory.

## Tools

A tool declares a name, a description, a Pydantic input model and a `run` method. Agents see only
`call(name, **params)`, which returns a `ToolResult`. The registry provides:

- **Validation:** bad input never reaches the tool.
- **Retries:** `TransientToolError` is retried up to three times with exponential backoff. Other
  errors fail at once.
- **Containment:** exceptions become failed results, so agents choose the fallback.
- **Least privilege:** each agent gets a scoped view and is refused any other tool.
- **Logging:** every call, retry and failure is recorded.

The registry does not enforce timeouts. Each network client must set its own, as the LLM client does.

## Failure behaviour

| Failure | Result |
|---|---|
| CRM times out briefly | Retried, then continues normally |
| CRM is down | Uses the cached profile and gives its date; without one, skips the dependent checks |
| Client has no CRM profile | Continues without one; the cache is not used, because this is an answer and not an outage |
| Invalid rows | Skipped and listed under `data_issues` |
| Unreadable holding | Portfolio checks are skipped, because the totals would be wrong |
| Unknown client, or missing or broken data file | Report with status `failed` |
| One check crashes | Listed as skipped; the others still run |
| Memory database unavailable | Run continues with a warning |
| Reviewer unavailable or interrupted | Items stay `pending`; never treated as approved |

## Memory

| | Short-term | Long-term |
|---|---|---|
| Implementation | `SessionContext` dataclass | SQLite file |
| Lifetime | One run | Across runs |
| Holds | Everything agents have produced so far | Runs, findings, reviewer decisions, last CRM profile |
| Used for | Passing work between agents, routing | Marking repeat findings, showing earlier decisions, CRM fallback |

An earlier rejection is shown to the reviewer, but it never suppresses a finding.

## Logging

Logs are written as JSON Lines to `.state/runs.jsonl`. Warnings also appear on stderr, and
`--verbose` shows the full flow. Every record has a `run_id` matching the report, so one run can be
extracted with:

```bash
grep '"run_id": "<run id>"' .state/runs.jsonl
```

Log events use client ids and finding types, not names, amounts or payees.
