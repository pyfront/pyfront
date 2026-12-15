"""Plain-ASCII reporting helpers for PyFront provisioning results."""

from __future__ import annotations

from .models import ProvisionReport, ProvisionStepResult

_STEP_ORDER_WIDTH = 10


def format_step(step: ProvisionStepResult) -> str:
    """Render one provisioning step using ASCII bracket tags safe on PowerShell 5.1/CMD."""
    tag_cell = f"[{step.tag}]".ljust(_STEP_ORDER_WIDTH)
    return f"{tag_cell} {step.message}"


def format_provision_report(
    report: ProvisionReport,
    *,
    quiet: bool = False,
    as_json: bool = False,
) -> str:
    """Format a `ProvisionReport` as plain ASCII text or compact JSON."""
    if as_json:
        return report.to_json()

    if quiet and report.ok and not report.has_host_dependency_issues:
        action_verb = "plan" if report.planned_only else "ready"
        return f"[{action_verb}]  {report.project_dir} ({report.elapsed_ms:.1f} ms)"

    lines: list[str] = []
    if quiet:
        for step in report.steps:
            if not step.ok or step.tag in ("warn", "error", "download"):
                lines.append(format_step(step))
    else:
        for step in report.steps:
            lines.append(format_step(step))

    if report.remediations:
        lines.append("Remediation:")
        for hint in report.remediations:
            lines.append(f"  - {hint}")

    if not lines:
        status_tag = "ready" if report.ok else "error"
        lines.append(f"[{status_tag}]  {report.project_dir}")

    return "\n".join(lines)


def format_cli_provision_output(
    report: ProvisionReport,
    *,
    version: str,
) -> str:
    """Render concise CLI-friendly ASCII progress summary for `setup` and `dev`."""
    any_downloaded = any(r.downloaded for r in report.resources)
    lines = [f"PyFront {version}"]
    if any_downloaded:
        lines.append("Python-native frontend framework")
    lines.append("")

    if not any_downloaded and report.is_ready and not report.has_host_dependency_issues:
        for res in report.resources:
            if res.reused:
                label = res.name.replace("_", " ").title()
                if res.name == "pyodide" and res.version:
                    lines.append(f"[cache]    Pyodide {res.version} verified")
                elif res.name == "three" and res.version:
                    lines.append(f"[cache]    Three.js {res.version} verified")
                elif res.name == "client_packages":
                    lines.append("[cache]    Browser dependencies verified")
                elif res.name == "lockfile":
                    lines.append("[cache]    Dependency lockfile verified")
                else:
                    lines.append(f"[cache]    {label} verified")
        for step in report.steps:
            if step.step == "detect" and "overrides" in step.message:
                lines.append(format_step(step))
        lines.append("[ready]    No downloads required")
        return "\n".join(lines)

    for step in report.steps:
        if (
            any_downloaded
            or not step.ok
            or (report.planned_only and not report.is_ready and step.tag == "plan")
            or step.tag in ("warn", "error", "download", "ready")
        ):
            lines.append(format_step(step))

    if report.remediations and (not report.ok or not report.is_ready):
        lines.append("")
        lines.append("Suggested action:")
        for hint in report.remediations:
            lines.append(f"  {hint}")

    return "\n".join(lines)


def format_host_dependency_failure(report: ProvisionReport) -> str:
    """Render actionable host dependency failure without modifying the Python environment."""
    bad = [h for h in report.host_dependencies if h.status != "ok"]
    lines = ["PyFront could not start.", ""]
    for issue in bad:
        header = (
            "Missing server dependency:"
            if issue.status == "missing"
            else "Incompatible server dependency:"
        )
        lines.append(header)
        lines.append(issue.requirement)
        if issue.installed_version:
            lines.append(f"Installed: {issue.installed_version}")
        lines.append("")
    lines.append("Run:")
    lines.append("uv sync")
    lines.append("")
    lines.append("PyFront did not modify your Python environment.")
    return "\n".join(lines)
