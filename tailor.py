"""Resume-tailoring suggestions from Claude, one job at a time."""
from __future__ import annotations

import json
import re
from pathlib import Path

from sources import Job


def load_resume(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Resume not found at {p.resolve()} — set resume_path in config.yaml")
    if p.suffix.lower() == ".docx":
        import docx
        return "\n".join(par.text for par in docx.Document(p).paragraphs)
    if p.suffix.lower() == ".pdf":
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(p).pages)
    return p.read_text(encoding="utf-8")


SYSTEM = """You are an experienced technical recruiter helping a candidate tailor their resume.
Be specific and honest: only suggest emphasizing things the resume actually supports.
Never invent experience, titles, metrics or skills. If a requirement is a genuine gap,
say so plainly instead of papering over it."""


def suggest_tweaks(job: Job, resume: str, client, cfg: dict) -> dict:
    prompt = f"""RESUME:
{resume[:15000]}

CANDIDATE'S REQUIREMENTS FOR A ROLE:
{cfg.get('candidate_requirements', 'none stated')}

JOB POSTING — {job.title} at {job.company} ({job.location}{', listed as remote' if job.remote else ''}):
{job.description[:12000]}

Return ONLY a JSON object with these keys:
- "fit_score": integer 1-10, how well the resume as written matches the must-haves
- "summary": one sentence on overall fit
- "red_flags": ways the posting conflicts with the candidate's requirements, read from the
  description itself rather than the board's labels (e.g. "Requires 2 days/week in the
  Austin office", "Manages a team of 4 engineers"). Empty list if none.
- "tweaks": 3-6 concrete edits, each naming the resume section and what to change and why,
  tied to this posting's stated requirements
- "keywords": important terms from the posting missing from the resume that the candidate
  could honestly add
- "gaps": requirements the resume doesn't support (empty list if none)"""

    resp = client.messages.create(
        model=cfg["model"], max_tokens=1500, system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {"summary": "Could not parse suggestions.", "tweaks": [text[:1000]]}


def write_tailoring_note(job: Job, s: dict, out_dir: str) -> Path:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", f"{job.company}-{job.title}".lower()).strip("-")[:80]
    path = Path(out_dir) / f"{slug}.md"
    lines = [
        f"# {job.title} — {job.company}",
        "",
        f"**Fit:** {s.get('fit_score', '?')}/10 — {s.get('summary', '')}",
        f"**Posting:** {job.company_url or job.board_url}",
        "",
        "## Red flags",
        *([f"- {r}" for r in s.get("red_flags", [])] or ["_none_"]),
        "",
        "## Suggested resume edits",
        *[f"- {t}" for t in s.get("tweaks", [])],
        "",
        "## Keywords to work in (only if true)",
        ", ".join(s.get("keywords", [])) or "_none_",
        "",
        "## Gaps to be ready to address",
        *([f"- {g}" for g in s.get("gaps", [])] or ["_none_"]),
    ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path
