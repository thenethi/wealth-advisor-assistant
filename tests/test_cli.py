import json
from pathlib import Path

import pytest

from wealth_advisor.cli import main

DATA = Path(__file__).parent.parent / "data"


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def run(*args):
        files = ["--clients-file", str(DATA / "clients.json"),
                 "--crm-file", str(DATA / "crm_profiles.json")]  # fmt: skip
        return main([*args, *(files if args[0] == "run" else [])])

    return run


@pytest.mark.parametrize(
    ("client", "review", "code"),
    [("C002", "defer", 0), ("C001", "approve", 0), ("C001", "defer", 3), ("C999", "defer", 1)],
)
def test_exit_codes(cli, client, review, code):
    assert cli("run", client, "--review", review) == code


def test_json_output_is_valid_and_saved(cli, capsys, tmp_path):
    cli("run", "C001", "--review", "defer", "--format", "json", "--output", "out/report.json")
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads((tmp_path / "out" / "report.json").read_text())
    assert printed["status"] == "pending_review"


def test_logs_hold_no_client_names(cli, tmp_path):
    cli("run", "C001", "--review", "defer")
    log = (tmp_path / ".state" / "runs.jsonl").read_text()
    assert "routed" in log and "Maya" not in log


def test_history_and_clients(cli, capsys):
    cli("run", "C002")
    capsys.readouterr()
    assert cli("history", "C002") == 0
    assert "completed" in capsys.readouterr().out
    assert main(["clients", "--clients-file", str(DATA / "clients.json")]) == 0
    assert capsys.readouterr().out.split() == ["C001", "C002", "C003", "C004", "C005"]


def test_missing_data_file_is_a_clean_error(cli, capsys):
    assert main(["clients", "--clients-file", "nope.json"]) == 1
    assert "Error:" in capsys.readouterr().err


def test_llm_flag_without_settings_uses_template(cli, capsys, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert cli("run", "C002", "--llm") == 0
    assert "template summary" in capsys.readouterr().err
