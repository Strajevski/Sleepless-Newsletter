"""Read-only views of newsletter archives for the optional Discord bot."""

from __future__ import annotations

import json
import re
import io
import zipfile
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote

from circus_newsletter.clock import event_at, load_schedule
from circus_newsletter.core import BLOCKING_FLAGS, _issue_date, issue_for
from circus_newsletter.settings import data_directory


def issue_week(value: str | None, schedule: dict, now: datetime) -> str:
    if value is None:
        return issue_for(now, schedule)[0]
    match = re.fullmatch(r"(\d{4})-W?(\d{2})", value.strip(), re.I)
    if not match:
        raise ValueError("Week must look like 2026-W47 or 2026-47")
    week = f"{match.group(1)}-W{match.group(2)}"
    _issue_date(week, schedule)  # Also rejects invalid ISO weeks.
    return week


def _directory(root: Path, week: str) -> Path:
    base = (data_directory(root) / "issues").resolve()
    path = base / week
    if path.is_symlink() or not path.resolve().is_relative_to(base):
        raise ValueError("Unsafe issue directory")
    return path


def _safe_file(directory: Path, relative: str) -> Path:
    path = directory / relative
    if (Path(relative).is_absolute() or ".." in Path(relative).parts
            or path.is_symlink() or not path.resolve().is_relative_to(directory.resolve())):
        raise ValueError("Unsafe archived path")
    return path


def submission_records(root: Path, week: str) -> list[dict]:
    directory = _directory(root, week)
    records = []
    for path in sorted((directory / "submissions").glob("*.json")):
        if path.is_symlink() or not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("Unsafe submission metadata")
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record.get("issue_week") != week or not isinstance(record.get("submission_id"), str)
                or path.stem != record["submission_id"]):
            raise ValueError("Submission metadata does not match its archive location")
        records.append(record)
    return sorted(records, key=lambda r: (str(r.get("display_name", "")).casefold(),
                                            str(r.get("received_at", "")), r["submission_id"]))


def submission_list(root: Path, week: str) -> str:
    records = submission_records(root, week)
    if not records:
        return f"{week}: no archived submissions."
    lines = [f"{week}: {len(records)} archived submission(s)"]
    for record in records:
        flags = set(record.get("flags", []))
        state = "held" if flags & BLOCKING_FLAGS else "eligible"
        lines.append(f"• {record.get('display_name', 'Unknown')} [{record.get('member_id', 'unknown')}] "
                     f"— {record['submission_id']} ({state}; {len(record.get('attachments', []))} attachment(s))")
    return "\n".join(lines)


def submission_contents(root: Path, week: str, contributor: str | None = None) -> str:
    directory = _directory(root, week)
    records = submission_records(root, week)
    if contributor:
        matches = [r for r in records if contributor.casefold() in {
            str(r.get("member_id", "")).casefold(), str(r.get("display_name", "")).casefold()}]
        if not matches:
            return f"{week}: no submissions for that contributor. Use /sleepless submissions list."
        ids = {r.get("member_id") for r in matches}
        if len(ids) > 1:
            return f"{week}: contributor name is ambiguous. Use the member ID from the list."
        records = matches
    if not records:
        return f"{week}: no archived submissions."
    sections = []
    for record in records:
        markdown = _safe_file(directory, str(record.get("parsed_markdown", "")))
        if not markdown.is_file():
            raise FileNotFoundError(f"Parsed submission missing: {record['submission_id']}")
        content = markdown.read_text(encoding="utf-8")
        if not content.startswith("---\n") or "\n---\n\n" not in content:
            raise ValueError("Archived submission format is invalid")
        body = content.split("\n---\n\n", 1)[1].strip()
        flags = set(record.get("flags", []))
        state = "held" if flags & BLOCKING_FLAGS else "eligible"
        sections.append(f"{record.get('display_name', 'Unknown')} — {record['submission_id']} ({state})\n"
                        f"Subject: {record.get('subject', '')}\n"
                        f"Attachments: {', '.join(a.get('original_filename', '') for a in record.get('attachments', [])) or 'none'}\n\n"
                        f"{body or '[no text body]'}")
    return "\n\n---\n\n".join(sections)


def issue_state(root: Path, week: str) -> tuple[str, Path | None]:
    directory = _directory(root, week)
    journal = directory / "outbound/issue/delivery.json"
    result = directory / "editor-result.json"
    if journal.is_file():
        data = json.loads(journal.read_text(encoding="utf-8"))
        states = data.get("status", {})
        if states and all(value == "sent" for value in states.values()):
            label = "delivered (SMTP accepted for every recipient)"
        elif any(value in {"sending", "uncertain"} for value in states.values()):
            label = "delivery uncertain or incomplete"
        else:
            label = "delivery incomplete"
    elif result.is_file():
        label = "generated but not delivered"
    elif (directory / "issue-preview.html").is_file():
        return "working preview; generation not confirmed", directory / "issue-preview.html"
    elif (directory / "issue-input-final.md").is_file():
        label = "input frozen; issue not generated"
    elif directory.is_dir():
        label = "working issue; no generated preview"
    else:
        return "no archived issue", None
    if not result.is_file():
        return label, None
    manifest = json.loads(result.read_text(encoding="utf-8"))
    if manifest.get("issue_week") != week:
        raise ValueError("Issue manifest does not match its archive location")
    for filename in ("issue-preview.html", "issue.txt"):
        path = _safe_file(directory, filename)
        if path.is_file():
            return label, path
    return label + "; generated file missing", None


def issue_attachment(root: Path, week: str, path: Path) -> tuple[str, bytes]:
    """Package an HTML preview with only the images it references."""
    directory = _directory(root, week)
    if path.suffix != ".html":
        return f"{week}{path.suffix}", path.read_bytes()
    html = path.read_text(encoding="utf-8")
    names = sorted(set(unquote(name) for name in re.findall(r'src="attachments/([^"]+)"', html)))
    if not names:
        return f"{week}.html", html.encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("issue-preview.html", html)
        for name in names:
            image = _safe_file(directory, "attachments/" + name)
            if not image.is_file():
                raise FileNotFoundError(f"Preview image missing: {name}")
            archive.write(image, "attachments/" + name)
    return f"{week}-preview.zip", output.getvalue()


def schedule_summary(root: Path, now: datetime) -> str:
    schedule = load_schedule(root)
    current = issue_week(None, schedule, now)
    sunday = datetime.fromisocalendar(int(current[:4]), int(current[-2:]), 7).date()
    events = []
    for shift in (-7, 0, 7, 14):
        iso = (sunday + timedelta(days=shift)).isocalendar()
        week = f"{iso.year}-W{iso.week:02d}"
        for name in ("invitation", "reminder", "cutoff", "media", "retry", "issue_send"):
            at = event_at(week, name, schedule)
            if at >= now:
                events.append((at, week, name))
    events.sort()
    lines = [f"Current newsletter week: {current}",
             f"Intake interval: {schedule['intake_interval_minutes']} minutes",
             "Next configured events (UTC):"]
    lines += [f"• {at.strftime('%Y-%m-%d %H:%M')} — {week} {name.replace('_', ' ')}"
              for at, week, name in events[:8]]
    return "\n".join(lines)


def status_summary(root: Path, now: datetime) -> str:
    schedule = load_schedule(root)
    current = issue_week(None, schedule, now)
    base = data_directory(root) / "issues"
    weeks = sorted(p.name for p in base.glob("????-W??") if p.is_dir())
    generated = [w for w in weeks if (base / w / "editor-result.json").is_file()]
    delivered = [w for w in weeks if issue_state(root, w)[0].startswith("delivered")]
    state, _ = issue_state(root, current)
    settings = json.loads((root / "config/delivery.json").read_text(encoding="utf-8"))
    holds = settings.get("issue_holds", {})
    lines = [f"Current week: {current} — {state}",
             f"Latest generated: {generated[-1] if generated else 'none'}",
             f"Latest fully delivered: {delivered[-1] if delivered else 'none'}",
             f"Current issue hold: {'yes' if current in holds else 'no'}"]
    if len(weeks) > 0:
        closed = [w for w in weeks if w < current]
        if closed:
            lines.append(f"Most recent archived earlier week: {closed[-1]} — {issue_state(root, closed[-1])[0]}")
    for stage in ("intake", "delivery"):
        path = data_directory(root) / "state" / "runs" / f"{stage}.json"
        if path.is_file():
            run = json.loads(path.read_text(encoding="utf-8"))
            lines.append(f"{stage.title()} last success: {run.get('latest_success_at') or 'none'}; "
                         f"last failure: {run.get('latest_failure_at') or 'none'}")
        else:
            lines.append(f"{stage.title()} run history: unavailable")
    lines.append(_task_summary(root))
    return "\n".join(lines)


def _task_summary(root: Path) -> str:
    if os.name != "nt":
        return "Task Scheduler: unavailable on this host"
    script = r"""$ErrorActionPreference='Stop'
$rootPath=$env:CIRCUS_BOT_INSTALL_ROOT
. (Join-Path $rootPath 'scripts\task_ownership.ps1')
$names=@('Circus Newsletter Final Build','Circus Newsletter Delivery','Circus Newsletter Discord Bot')
$rows=@(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop | Where-Object {
  $_.TaskName -in $names -and (Get-CircusTaskOwnership -Task $_ -Root $rootPath)
} | ForEach-Object {
  $info=Get-ScheduledTaskInfo -TaskName $_.TaskName -TaskPath '\' -ErrorAction Stop
  [pscustomobject]@{name=$_.TaskName;state=[string]$_.State;enabled=[bool]$_.Settings.Enabled;
    last_run=$info.LastRunTime.ToString('o');last_result=$info.LastTaskResult}
})
ConvertTo-Json -InputObject $rows -Compress"""
    environment = os.environ.copy()
    environment["CIRCUS_BOT_INSTALL_ROOT"] = str(root)
    try:
        result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive",
                                 "-ExecutionPolicy", "Bypass", "-Command", script],
                                env=environment, capture_output=True, text=True,
                                timeout=10, check=True)
        tasks = json.loads(result.stdout)
        if not isinstance(tasks, list) or not tasks:
            return "Owned scheduled tasks: none found"
        return "Owned tasks: " + "; ".join(
            f"{task['name'].removeprefix('Circus Newsletter ')} {task['state']} "
            f"(enabled={task['enabled']}, last result={task['last_result']})"
            for task in tasks)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return "Task Scheduler: unavailable"
