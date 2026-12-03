"""Resume-tailoring suggestions from Claude, one job at a time."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from sources import Job


def _parse_resume(src, suffix: str) -> str:
    """src is a path or a binary file object; suffix picks the parser."""
    if suffix == ".docx":
        import docx
        return "\n".join(par.text for par in docx.Document(src).paragraphs)
    if suffix == ".pdf":
        from pypdf import PdfReader
        return "\n".join(page.extract_text() or "" for page in PdfReader(src).pages)
    if isinstance(src, Path):
        return src.read_text(encoding="utf-8")
    return src.read().decode("utf-8", errors="replace")


_GDOC = "application/vnd.google-apps.document"
_DRIVE_SUFFIX = {
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/pdf": ".pdf",
}


def _load_drive_resume(url: str, creds_path: str) -> str:
    """Read a Google Doc, or a .docx/.pdf/.md/.txt stored in Drive, with the service account."""
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    m = re.search(r"/d/([\w-]+)", url) or re.search(r"[?&]id=([\w-]+)", url)
    if not m:
        raise ValueError(f"Can't find a file ID in resume_path: {url}")
    creds = Credentials.from_service_account_file(
        creds_path, scopes=["https://www.googleapis.com/auth/drive.readonly"])
    session = AuthorizedSession(creds)
    api = f"https://www.googleapis.com/drive/v3/files/{m.group(1)}"

    def get(path="", **params):
        r = session.get(api + path, params={"supportsAllDrives": "true", **params}, timeout=60)
        if r.status_code == 404:
            raise SystemExit(
                f"Can't open the resume in Google Drive. Share it (Viewer access) with the "
                f"service account email in {creds_path}: {creds.service_account_email}"
            )
        if r.status_code == 403:
            raise SystemExit(f"Google Drive refused the resume download: {r.text[:300]}")
        r.raise_for_status()
        return r

    meta = get(fields="name,mimeType").json()
    if meta["mimeType"] == _GDOC:
        return get("/export", mimeType="text/plain").content.decode("utf-8-sig")
    if meta["mimeType"].startswith("application/vnd.google-apps."):
        raise ValueError(f"resume_path points to '{meta['name']}', which isn't a document.")
    suffix = _DRIVE_SUFFIX.get(meta["mimeType"]) or Path(meta["name"]).suffix.lower()
    return _parse_resume(io.BytesIO(get(alt="media").content), suffix)


def load_resume(path: str, creds_path: str = "google-service-account.json") -> str:
    """path is a local file, or a Google Drive / Google Docs link."""
    if path.startswith(("http://", "https://")):
        return _load_drive_resume(path, creds_path)
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Resume not found at {p.resolve()} — set resume_path in config.yaml")
    return _parse_resume(p, p.suffix.lower())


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
        # Room for the model's thinking as well as the answer; both count against max_tokens.
        model=cfg["model"], max_tokens=16000, system=SYSTEM,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in resp.content if b.type == "text")
    m = re.search(r"\{.*\}", text, re.S)
    try:
        s = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        s = None
    if not isinstance(s, dict) or not s:
        # Raise so main.py skips the job without saving it; it is retried next run.
        raise RuntimeError(f"no tailoring suggestions returned (stop_reason: {resp.stop_reason})")
    return s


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
