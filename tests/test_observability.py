import json
import logging

from wealth_advisor.observability import configure_logging, get_logger, log_event, run_id_var


def test_json_log_carries_run_id_and_fields(tmp_path):
    log_file = tmp_path / "logs" / "run.jsonl"
    configure_logging(log_file)
    token = run_id_var.set("abc")
    try:
        log_event(get_logger("test"), "something_happened", count=3)
    finally:
        run_id_var.reset(token)
    record = json.loads(log_file.read_text())
    assert (record["event"], record["run_id"], record["count"]) == ("something_happened", "abc", 3)


def test_unwritable_log_file_does_not_raise(tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("")
    configure_logging(blocker / "run.jsonl")
    assert "log_file_unavailable" in capsys.readouterr().err


def test_console_is_quiet_unless_verbose(capsys):
    configure_logging()
    log_event(get_logger("test"), "routine")
    log_event(get_logger("test"), "problem", logging.WARNING)
    err = capsys.readouterr().err
    assert "problem" in err and "routine" not in err
