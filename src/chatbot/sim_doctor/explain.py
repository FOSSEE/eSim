"""Turn a report into words: a grounded prompt for the local LLM, plus an
offline explanation that needs no model at all.

The checks are deterministic; the model only explains them. The prompt
gives it the measured facts and tells it not to invent others, which keeps
a 3B model (eSim's default qwen2.5:3b) on track.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Optional

from .findings import ERROR, INFO, WARNING
from .report import Report

OLLAMA_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen2.5:3b"
MAX_NETLIST_LINES = 30

SYSTEM_PROMPT = (
    "You are the Simulation Doctor inside eSim. A student's simulation"
    " finished without an error, but automatic checks found the problems"
    " listed below. They are measured facts. For each problem, write at"
    " most three short sentences: what it means for the circuit, then"
    " exactly what to change in eSim. Use only the facts and the netlist"
    " given; do not guess other causes and do not invent values. If one"
    " problem causes another, say so. Write each problem once and do not"
    " repeat yourself. Keep the whole answer under 150 words."
)


def build_prompt(report: Report) -> str:
    """Turn a report into the prompt the language model answers.

    The netlist part keeps only the circuit and analysis lines: the
    assistant gives the model a small context window, and a prompt that
    fills it makes a small model lose the instructions and repeat itself.
    """
    # Netlist problems first: they are usually the cause of what the
    # results show. Notes are left out when there are real problems,
    # to keep the prompt short; the findings card still shows them.
    findings = [f for f in report.findings if f.severity != INFO]
    findings = findings or list(report.findings)
    findings.sort(key=lambda f: f.stage != "pre-run")
    lines = [f"The Simulation Doctor found {len(findings)} problem(s):"]
    for i, f in enumerate(findings, 1):
        lines.append(f"{i}. {f.title} ({f.code})")
        lines.append(f"   Facts: {f.detail}")
        lines.append(f"   Known fix: {f.suggestion}")
    if report.netlist is not None:
        body = []
        in_control = False
        for line in report.netlist.lines[1:]:  # line 1 is the title
            low = line.strip().lower()
            if low.startswith(".control"):
                in_control = True
            if not in_control and low and not low.startswith(("*", ".end")):
                body.append(line.strip())
            if low.startswith(".endc"):
                in_control = False
        lines.append("")
        lines.append("Netlist:")
        lines.extend(body[:MAX_NETLIST_LINES])
    return "\n".join(lines)


def offline_explanation(report: Report) -> str:
    """A complete explanation built from the findings alone (no LLM)."""
    if not report.findings:
        extra = (" " + " ".join(report.notes)) if report.notes else ""
        return "The Simulation Doctor found no problems." + extra
    out = [f"Simulation Doctor: {report.summary()}.", ""]
    for f in report.findings:
        tag = {ERROR: "Error", WARNING: "Warning"}.get(f.severity, "Note")
        out.append(f"{tag} ({f.code}): {f.title}")
        out.append(f"  {f.detail}")
        out.append(f"  What to do: {f.suggestion}")
        out.append("")
    for note in report.notes:
        out.append(f"Note: {note}")
    return "\n".join(out).rstrip()


def ask_ollama(
    report: Report,
    model: str = DEFAULT_MODEL,
    url: str = OLLAMA_URL,
    timeout: float = 120.0,
) -> Optional[str]:
    """Ask the local model to explain the report. Returns None when Ollama is
    not running or fails, so callers fall back to offline_explanation()."""
    if not report.findings:
        return None
    payload = json.dumps({
        "model": model,
        "stream": False,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_prompt(report)},
        ],
        "options": {"temperature": 0.2},
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{url}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return None
    text = (body.get("message") or {}).get("content", "").strip()
    return text or None


def explain(
    report: Report, use_llm: bool = True, model: str = DEFAULT_MODEL
) -> str:
    """Explain a report, by the local model if possible, else
    without it.
    """
    if use_llm:
        answer = ask_ollama(report, model=model)
        if answer:
            return answer
    return offline_explanation(report)
