"""Regenerates the mock data in data/. Seeded, so the output never changes between runs."""

import json
import random
from datetime import date, timedelta
from pathlib import Path

AS_OF = date(2025, 6, 30)
BROAD_FUNDS = {"US-EQ", "GLOBAL-EQ", "BOND-AGG", "BOND-GOV", "BOND-CORP"}
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def month_starts(count: int) -> list[date]:
    year, month = AS_OF.year, AS_OF.month
    starts = []
    for _ in range(count):
        starts.append(date(year, month, 1))
        year, month = (year - 1, 12) if month == 1 else (year, month - 1)
    return starts[::-1]


class Ledger:
    def __init__(self, prefix: str) -> None:
        self._prefix = prefix
        self.rows: list[dict] = []

    def add(self, day: date, amount: float, category: str, description: str, country="US") -> None:
        self.rows.append(
            {
                "id": f"{self._prefix}-{len(self.rows) + 1:03d}",
                "date": day.isoformat(),
                "amount": round(amount, 2),
                "category": category,
                "description": description,
                "country": country,
            }
        )


def routine(rng: random.Random, prefix: str, months: int, salary: float, rent: float) -> Ledger:
    """Salary, rent and everyday spending that should not trigger any check."""
    ledger = Ledger(prefix)
    for start in month_starts(months):
        ledger.add(start, salary, "salary", "Employer payroll")
        ledger.add(start + timedelta(days=1), -rent, "housing", "Rent")
        for week in range(4):
            day = start + timedelta(days=3 + week * 7)
            ledger.add(day, -rng.uniform(120, 180), "groceries", "Fresh Market")
        for offset in (10, 20):
            day = start + timedelta(days=offset)
            ledger.add(day, -rng.uniform(60, 110), "dining", "Corner Bistro")
    return ledger


def holding(symbol: str, asset_class: str, value: float) -> dict:
    row = {"symbol": symbol, "asset_class": asset_class, "value": value}
    if symbol in BROAD_FUNDS:
        row["diversified"] = True
    return row


def client(client_id: str, name: str, holdings: list, ledger: Ledger) -> dict:
    return {
        "client_id": client_id,
        "name": name,
        "currency": "USD",
        "as_of": AS_OF.isoformat(),
        "holdings": holdings,
        "transactions": ledger.rows,
    }


def build_clients() -> list[dict]:
    rng = random.Random(42)

    # C001: suspicious transactions and a portfolio too risky for the client's profile.
    c1 = routine(rng, "C001", 6, salary=12000, rent=3200)
    c1.add(date(2025, 6, 12), -48000, "transfer", "Wire to Northgate Holdings")
    c1.add(date(2025, 6, 17), -940, "dining", "Harbour Club")
    c1.add(date(2025, 6, 18), -640, "travel", "Hotel Miramar", country="PT")
    c1.add(date(2025, 6, 21), -89.99, "subscriptions", "StreamBox Annual")
    c1.add(date(2025, 6, 21), -89.99, "subscriptions", "StreamBox Annual")

    # C002: healthy. The system should stay quiet.
    c2 = routine(rng, "C002", 6, salary=9000, rent=2400)

    # C003: a messy export, and no CRM profile.
    c3 = routine(rng, "C003", 5, salary=7000, rent=1900)
    c3.rows[4]["amount"] = "not-a-number"
    del c3.rows[9]["date"]
    c3.rows.append(dict(c3.rows[0]))
    c3.add(date(2025, 7, 15), -150, "groceries", "Fresh Market")
    messy_holdings = [holding("BOND-AGG", "bond", 60000), holding("CASH", "cash", -500)]

    # C004: joined two weeks ago, so there is little history to judge by.
    c4 = Ledger("C004")
    c4.add(date(2025, 6, 16), 150000, "transfer", "Opening deposit")
    c4.add(date(2025, 6, 20), -85, "dining", "Corner Bistro")

    # C005: spending is climbing and cash is running out.
    c5 = routine(rng, "C005", 6, salary=6000, rent=2600)
    for day, amount in ((7, 1450), (14, 1600), (22, 1500)):
        c5.add(date(2025, 6, day), -amount, "home improvement", f"Kitchen contractor, stage {day}")

    return [
        client(
            "C001", "Maya Collins",
            [holding("TECHX", "equity", 210000), holding("GLOBAL-EQ", "equity", 160000),
             holding("BOND-AGG", "bond", 60000), holding("CASH", "cash", 50000)], c1),
        client(
            "C002", "Daniel Osei",
            [holding("US-EQ", "equity", 90000), holding("GLOBAL-EQ", "equity", 80000),
             holding("BOND-AGG", "bond", 70000), holding("BOND-GOV", "bond", 50000),
             holding("CASH", "cash", 40000)], c2),
        client("C003", "Priya Raman", messy_holdings, c3),
        client(
            "C004", "Tom Becker",
            [holding("US-EQ", "equity", 30000), holding("GLOBAL-EQ", "equity", 30000),
             holding("BOND-AGG", "bond", 30000), holding("CASH", "cash", 60000)], c4),
        client(
            "C005", "Elena Duarte",
            [holding("BOND-AGG", "bond", 20000), holding("BOND-GOV", "bond", 20000),
             holding("BOND-CORP", "bond", 17000), holding("US-EQ", "equity", 20000),
             holding("CASH", "cash", 3500)], c5),
    ]  # fmt: skip


def profile(client_id: str, risk: str, goals: list[str], last_contact: date) -> dict:
    return {
        "client_id": client_id,
        "risk_profile": risk,
        "home_country": "US",
        "goals": goals,
        "last_contact": last_contact.isoformat(),
    }


def build_profiles() -> list[dict]:
    return [
        profile("C001", "moderate", ["Retire at 60"], date(2024, 11, 4)),
        profile("C002", "moderate", ["Buy a home"], date(2025, 5, 12)),
        profile("C004", "moderate", ["Build long-term savings"], date(2025, 6, 16)),
        profile("C005", "conservative", ["Preserve capital"], date(2025, 4, 2)),
    ]


def write(name: str, document: dict) -> None:
    (DATA_DIR / name).write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    DATA_DIR.mkdir(exist_ok=True)
    write("clients.json", {"clients": build_clients()})
    write("crm_profiles.json", {"profiles": build_profiles()})
