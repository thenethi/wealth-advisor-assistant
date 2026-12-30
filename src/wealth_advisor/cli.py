"""Command-line interface."""

import argparse
import sys
from pathlib import Path

from wealth_advisor.app import Settings, build_orchestrator
from wealth_advisor.errors import WealthAdvisorError
from wealth_advisor.memory.long_term import SQLiteMemory
from wealth_advisor.models import AdvisoryReport, Decision, RunStatus
from wealth_advisor.observability import configure_logging
from wealth_advisor.rendering import render_text
from wealth_advisor.review import ConsoleReviewer, FixedReviewer, Reviewer
from wealth_advisor.tools.client_data import ClientDataTool
from wealth_advisor.tools.crm import CRMMode
from wealth_advisor.tools.summary import ChatCompletionsClient

EXIT_OK, EXIT_FAILED, EXIT_PENDING = 0, 1, 3


def _parser() -> argparse.ArgumentParser:
    defaults = Settings()
    parser = argparse.ArgumentParser(prog="wealth-advisor", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="analyse one client")
    run.add_argument("client_id")
    run.add_argument("--clients-file", type=Path, default=defaults.clients_file)
    run.add_argument("--crm-file", type=Path, default=defaults.crm_file)
    run.add_argument("--db", type=Path, default=defaults.database)
    run.add_argument(
        "--crm-mode", type=CRMMode, choices=list(CRMMode), default=CRMMode.OK,
        help="simulate CRM behaviour",
    )  # fmt: skip
    run.add_argument(
        "--review", choices=["ask", "defer", "approve", "reject"],
        help="how to decide high-priority items (default: ask at a terminal, otherwise defer)",
    )  # fmt: skip
    run.add_argument("--llm", action="store_true", help="write the summary with an LLM (LLM_*)")
    run.add_argument("--format", choices=["text", "json"], default="text")
    run.add_argument("--output", type=Path, help="also write the JSON report to this file")
    run.add_argument("--log-file", type=Path, default=Path(".state/runs.jsonl"))
    run.add_argument("--verbose", action="store_true", help="show the execution flow on stderr")

    clients = commands.add_parser("clients", help="list client ids")
    clients.add_argument("--clients-file", type=Path, default=defaults.clients_file)

    history = commands.add_parser("history", help="show earlier runs for a client")
    history.add_argument("client_id")
    history.add_argument("--db", type=Path, default=defaults.database)
    return parser


def _reviewer(choice: str | None) -> Reviewer:
    if choice is None:
        choice = "ask" if sys.stdin.isatty() else "defer"
    if choice == "ask":
        # Prompts go to stderr so stdout stays valid JSON when piped.
        def ask(prompt: str) -> str:
            print(prompt, end="", file=sys.stderr, flush=True)
            return input()

        return ConsoleReviewer(ask=ask, show=lambda text: print(text, file=sys.stderr))
    decision = {
        "defer": Decision.PENDING,
        "approve": Decision.APPROVED,
        "reject": Decision.REJECTED,
    }[choice]
    note = None if choice == "defer" else f"Decided by --review {choice}"
    return FixedReviewer(decision, note)


def _run(args: argparse.Namespace) -> int:
    configure_logging(args.log_file, args.verbose)
    llm = None
    if args.llm:
        llm = ChatCompletionsClient.from_env()
        if llm is None:
            print("LLM_BASE_URL, LLM_API_KEY and LLM_MODEL are not all set; "
                  "using the template summary.", file=sys.stderr)  # fmt: skip
    settings = Settings(args.clients_file, args.crm_file, args.db, args.crm_mode)
    report = build_orchestrator(settings, _reviewer(args.review), llm).run(args.client_id)

    print(report.model_dump_json(indent=2) if args.format == "json" else render_text(report))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return _exit_code(report)


def _exit_code(report: AdvisoryReport) -> int:
    return {RunStatus.FAILED: EXIT_FAILED, RunStatus.PENDING_REVIEW: EXIT_PENDING}.get(
        report.status, EXIT_OK
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "clients":
            print("\n".join(ClientDataTool(args.clients_file).client_ids()))
        else:
            for run in SQLiteMemory(args.db).history(args.client_id):
                print(f"{run.created_at[:16]}  {run.status:<24} {run.summary}")
        return EXIT_OK
    except (WealthAdvisorError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
