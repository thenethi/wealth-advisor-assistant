"""Plain-text view of a report. JSON is the primary output; this one is for reading."""

from wealth_advisor.models import AdvisoryReport


def render_text(report: AdvisoryReport) -> str:
    lines = [
        f"{report.client_name or 'Client'} ({report.client_id})",
        f"Status: {report.status}   CRM: {report.crm_source}   Run: {report.run_id}",
        "",
        report.summary,
    ]
    metrics = report.metrics
    if metrics:
        lines += ["", f"Portfolio: {metrics.total_value:,.2f} {report.currency}"]
        if metrics.allocation_pct:
            mix = ", ".join(f"{name} {pct}%" for name, pct in metrics.allocation_pct.items())
            lines.append(f"Allocation: {mix}")
    if report.recommendations:
        lines += ["", "Recommendations"]
    for rec in report.recommendations:
        lines.append(f"  [{rec.priority.upper()}] {rec.rationale}")
        lines.append(f"      Action: {rec.action}")
        lines.append(f"      Review: {rec.decision.replace('_', ' ')}")
        if rec.reviewer_note:
            lines.append(f"      Note: {rec.reviewer_note}")
        if rec.history_note:
            lines.append(f"      History: {rec.history_note}")
    lines += _section("Checks skipped", [f"{s.check}: {s.reason}" for s in report.skipped_checks])
    lines += _section("Data issues", [f"{i.field}: {i.message}" for i in report.data_issues])
    lines += _section("Warnings", report.warnings)
    return "\n".join(lines)


def _section(title: str, items: list[str]) -> list[str]:
    return ["", title, *(f"  - {item}" for item in items)] if items else []
