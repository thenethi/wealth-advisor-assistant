# Extending the system

## Connect a real CRM

Implement `CRMClient` from `tools/crm.py`. Return the raw profile, or `None` if there is none, and
raise an `OSError` (such as `TimeoutError`) for network problems so the registry retries:

```python
class HttpCRMClient:
    def get_profile(self, client_id: str) -> dict | None: ...
```

Then replace `MockCRMClient` in `app.py`. No agent changes.

## Add a check

1. Write a function in `analysis/detectors.py` that takes `CheckInput` and returns findings. Raise
   `NotEnoughData` if it cannot reach a conclusion.
2. Add its type to `FindingType` and its thresholds to `AnalysisConfig`.
3. Register it in `DEFAULT_CHECKS`.
4. Add the recommended action to `ACTIONS` in `agents/advisor.py`. A test fails if you forget.

Give findings an id that is stable between runs, so memory can recognise repeats.

## Add a tool

Subclass `Tool`, register it in `app.py`, and add its name to the `required_tools` of the agent that
needs it.

## Add an agent

Subclass `Agent`, add its output to `SessionContext`, then add a `Step`, a rule in `next_step()` and
a handler in `Orchestrator`.

## Change how review works

Implement `Reviewer` from `review.py`, for example to post to a chat channel. Return
`Decision.PENDING` when there is no answer yet.
