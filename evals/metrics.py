"""Agreement metrics and the text report. Pure functions, no API calls."""
from __future__ import annotations

from evals.labels import VERDICTS


def verdict_from_score(score: float, thresholds: dict) -> str:
    """Map a 1-10 fit score to a verdict: >= strong_fit is strong_fit, >= stretch is stretch."""
    if score >= thresholds["strong_fit"]:
        return "strong_fit"
    if score >= thresholds["stretch"]:
        return "stretch"
    return "skip"


def confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    """pairs are (your label, tool's verdict). Rows: your label; columns: the tool's."""
    m: dict[str, dict[str, int]] = {a: dict.fromkeys(VERDICTS, 0) for a in VERDICTS}
    for label, pred in pairs:
        m[label][pred] += 1
    return m


def agreement(pairs: list[tuple[str, str]]) -> float:
    return sum(a == b for a, b in pairs) / len(pairs) if pairs else 0.0


def format_matrix(m: dict[str, dict[str, int]]) -> str:
    w = max(len(v) for v in VERDICTS) + 2
    head = "you \\ tool".ljust(w + 2) + "".join(v.rjust(w) for v in VERDICTS)
    rows = [head] + [a.ljust(w + 2) + "".join(str(m[a][b]).rjust(w) for b in VERDICTS) for a in VERDICTS]
    return "\n".join(rows)


def format_report(run: dict) -> str:
    items = run["items"]
    scored = [i for i in items if i.get("predicted")]
    pairs = [(i["label"], i["predicted"]) for i in scored]
    lines = [
        f"Eval run {run['run_id']}",
        f"  labels: {run['labels']['name']} ({run['labels']['count']} postings)   matcher: {run['matcher']}",
        f"  model: {run['model']}   prompt: {run['prompt_version']}   extraction: {run['extraction_version']}",
        f"  thresholds: strong_fit >= {run['thresholds']['strong_fit']}, stretch >= {run['thresholds']['stretch']}",
        "",
        f"Agreement: {sum(a == b for a, b in pairs)}/{len(pairs)} = {agreement(pairs):.0%}",
    ]
    errors = [i for i in items if i.get("error")]
    if errors:
        lines.append(f"Errors: {len(errors)} posting(s) could not be scored (not counted above)")
    lines += ["", format_matrix(confusion(pairs)), ""]
    disagreements = [i for i in scored if i["label"] != i["predicted"]]
    lines.append(f"Disagreements ({len(disagreements)}):" if disagreements else "No disagreements.")
    for i in disagreements:
        r = i.get("reasoning", {})
        lines += [
            "",
            f"- {i['id']}: {i['title']} — {i['company']}",
            f"    you: {i['label']} ({i['reason']})",
            f"    tool: {i['predicted']} (score {i.get('score')})",
        ]
        if r.get("summary"):
            lines.append(f"    why: {r['summary']}")
        for flag in r.get("red_flags", []):
            lines.append(f"    red flag: {flag}")
        for rule in r.get("rules", []):
            lines.append(f"    rule: {rule}")
    for i in errors:
        lines += ["", f"- {i['id']}: ERROR {i['error']}"]
    return "\n".join(lines)
