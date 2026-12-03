# Senior Application Security Engineer — Quillfeather Labs

**Fit:** 10.0/10 (strong_fit) — Jordan's six years in application security, including SAST rollout in CI, threat modeling and prompt-injection testing for an LLM-based assistant, Python and Go code review, and GCP deployment experience, line up with nearly every required and preferred item in this individual-contributor, remote Senior AppSec role.
**Posting:** https://jobs.example.com/quillfeather/senior-appsec
**Grounding:** kept 5 suggestion(s) and 4 keyword(s), rejected 0 (tailor-v4-no-score)

## Red flags
_none_

## Suggested resume edits
- Summary: Application security engineer with 6 years in software security, the last 4 embedded with product teams. Rolled out SAST (Semgrep) in GitHub Actions CI/CD across 140 repositories and wrote the prompt-injection test plan and output-filtering design for an LLM-based support assistant. — Puts the posting's top requirements (5+ years, SAST tooling, CI/CD integration, securing LLM applications) in the first lines a recruiter or ATS reads. [facts: summary-years, harborline-semgrep, harborline-llm-security, skill-sast, tool-gha, tool-semgrep]
- Experience - Harborline Payments: Rolled out Semgrep SAST in GitHub Actions CI/CD across 140 repositories, with custom rules for the company's auth and payments libraries; cut new high-severity findings reaching main by 60%. — Uses the posting's exact terms 'SAST' and 'CI/CD' while keeping the measurable result, directly covering two required skills. [facts: harborline-semgrep, skill-sast, tool-semgrep, tool-gha]
- Experience - Harborline Payments: Secured the company's first LLM-based support assistant: ran the STRIDE threat model, wrote the prompt-injection test plan and designed output filtering (OWASP Top 10 for LLM Applications). — Makes the preferred 'experience securing LLM applications' explicit and ties it to the required OWASP Top 10 for LLM Applications knowledge. [facts: harborline-threat-models, harborline-llm-security, skill-owasp-llm, skill-threat-modeling]
- Skills: Practices: SAST (static analysis), DAST, threat modeling (STRIDE), secure code review, OWASP Top 10, OWASP Top 10 for LLM Applications (LLM security, prompt injection) — Adds the literal keyword 'SAST' and 'LLM security' to the skills section for ATS matching, alongside the OWASP terms the posting requires. [facts: skill-sast, skill-dast, skill-threat-modeling, skill-secure-code-review, skill-owasp-top10, skill-owasp-llm]
- Experience - Larkspur Health (Software Engineer): Built REST APIs in Java (Spring Boot) and Python (Flask) backed by PostgreSQL; containerized them with Docker and deployed to Google Cloud Platform (GCP) on Cloud Run. — Surfaces the 'GCP' abbreviation for the preferred cloud skill and shows hands-on Python, supporting the security-focused software engineering background the posting accepts. [facts: larkspur-swe, tool-gcp, skill-python, tool-docker, tool-postgres]

## Keywords to work in
SAST, CI/CD, GCP, LLM security

## Gaps to be ready to address
_none_

## Extracted requirements
- **Remote policy:** remote; **seniority:** senior; **location:** Remote, US
- **Required:** 5+ years in application security or security-focused software engineering, Python, SAST tooling, CI/CD integration, OWASP Top 10, OWASP Top 10 for LLM Applications
- **Preferred:** Go, Experience securing LLM applications, GCP

## Why this score (rules, see scoring.py)
- `+10.0  base: required 100% (6 met), preferred 100% (3 met) (weights 0.8/0.2)`
- **= 10.0/10 → strong_fit**

| | Requirement | Status | Why |
|---|---|---|---|
| requ | 5+ years in application security or security-focused software engineering | met | 6 >= 5 years; 67% of its words appear in your facts |
| requ | Python | met | you have Python |
| requ | SAST tooling | met | you have SAST |
| requ | CI/CD integration | met | you have CI/CD |
| requ | OWASP Top 10 | met | you have OWASP, OWASP Top 10 |
| requ | OWASP Top 10 for LLM Applications | met | you have LLM, OWASP, OWASP Top 10, OWASP Top 10 for LLM Applications |
| pref | Go | met | you have Go |
| pref | Experience securing LLM applications | met | you have LLM |
| pref | GCP | met | you have GCP |

## Rejected by the grounding check
_none_