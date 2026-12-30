"""Loads client financial data from a JSON file and cleans it."""

import json
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, TypeAdapter, ValidationError

from wealth_advisor.errors import NotFoundError, ToolError
from wealth_advisor.models import ClientData, DataIssue, Holding, LoadedClient, Transaction
from wealth_advisor.tools.base import Tool

Row = TypeVar("Row", Transaction, Holding)


class ClientQuery(BaseModel):
    client_id: str


class ClientDataTool(Tool):
    """One bad row should not lose the client, so rows are validated individually."""

    name = "load_client_data"
    description = "Load and validate a client's holdings and transactions."
    input_model = ClientQuery

    def __init__(self, path: Path) -> None:
        self._path = path

    def client_ids(self) -> list[str]:
        return [str(c["client_id"]) for c in self._read() if c.get("client_id")]

    def run(self, params: ClientQuery) -> LoadedClient:
        for raw in self._read():
            if str(raw.get("client_id")) == params.client_id:
                return self._clean(raw)
        raise NotFoundError(f"No financial data for client {params.client_id}")

    def _read(self) -> list[dict[str, Any]]:
        try:
            document = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError) as exc:
            raise ToolError(f"Cannot read client data file {self._path}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ToolError(f"Client data file is not valid JSON: {exc}") from exc
        clients = document.get("clients") if isinstance(document, dict) else None
        if not isinstance(clients, list):
            raise ToolError("Client data file must contain a 'clients' list")
        return [c for c in clients if isinstance(c, dict)]

    def _clean(self, raw: dict[str, Any]) -> LoadedClient:
        issues: list[DataIssue] = []
        holdings = _parse_rows(raw, "holdings", Holding, issues)
        holdings_complete = not issues
        transactions = _drop_repeated_ids(
            _parse_rows(raw, "transactions", Transaction, issues), issues
        )

        as_of = _parse_date(raw.get("as_of"))
        if as_of is None:
            if not transactions:
                raise ToolError("Client has no valid 'as_of' date and no transactions to infer it")
            as_of = max(t.date for t in transactions)
            issues.append(DataIssue(field="as_of", message=f"Missing or invalid; used {as_of}"))

        current = [t for t in transactions if t.date <= as_of]
        if len(current) < len(transactions):
            dropped = len(transactions) - len(current)
            issues.append(
                DataIssue(field="transactions", message=f"Ignored {dropped} dated after {as_of}")
            )

        client = ClientData(
            client_id=str(raw["client_id"]),
            name=str(raw.get("name") or "Unknown"),
            currency=str(raw.get("currency") or "USD"),
            as_of=as_of,
            holdings=holdings,
            transactions=sorted(current, key=lambda t: (t.date, t.id)),
            holdings_complete=holdings_complete,
        )
        return LoadedClient(client=client, issues=issues)


def _parse_date(value: Any) -> date | None:
    try:
        return TypeAdapter(date).validate_python(value)
    except ValidationError:
        return None


def _parse_rows(
    raw: dict[str, Any], field: str, model: type[Row], issues: list[DataIssue]
) -> list[Row]:
    rows = raw.get(field)
    if not isinstance(rows, list):
        issues.append(DataIssue(field=field, message="Missing or not a list; treated as empty"))
        return []
    parsed: list[Row] = []
    for index, row in enumerate(rows):
        try:
            parsed.append(model.model_validate(row))
        except ValidationError as exc:
            first = exc.errors()[0]
            where = ".".join(str(part) for part in first["loc"]) or "row"
            issues.append(
                DataIssue(field=f"{field}[{index}]", message=f"Skipped: {where}: {first['msg']}")
            )
    return parsed


def _drop_repeated_ids(rows: list[Transaction], issues: list[DataIssue]) -> list[Transaction]:
    """The same id twice is an export error; it is not a duplicate payment."""
    unique: dict[str, Transaction] = {}
    for row in rows:
        if row.id in unique:
            issues.append(
                DataIssue(field="transactions", message=f"Ignored repeated transaction id {row.id}")
            )
        else:
            unique[row.id] = row
    return list(unique.values())
