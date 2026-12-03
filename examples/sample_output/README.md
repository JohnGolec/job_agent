# Sample output

What one run of the pipeline produces for the **fictional** sample candidate (Jordan Avery,
`examples/facts.yaml`) against the three sample postings (`examples/sample_postings.jsonl`).
Generated with `python main.py` on 2026-12-03 (Claude Sonnet 5.5, `tailor-v4-no-score`,
`extract-v1`). Your own runs write to `output/`, which is gitignored.

## The run

```
Config: config.yaml
Reading postings from examples/sample_postings.jsonl…
3 new postings to process.

[1/3] Senior Application Security Engineer — Quillfeather Labs
    fit 10.0/10 (strong_fit); 5 suggestions kept, 0 rejected by grounding check
    (9,089 tokens, ~$0.040)
[2/3] Product Security Engineer — Brightmoor Health Systems
    fit 3.0/10 (skip); not tailored
    (2,116 tokens, ~$0.005)
[3/3] Staff Cloud Security Engineer — Tessellate Cloud
    fit 1.0/10 (skip); not tailored
    (2,180 tokens, ~$0.006)

Done. Added 3 jobs to output/job_tracker.xlsx; notes in output/tailoring/
Usage: 13,385 tokens in 4 Claude calls, ~$0.05; cache 0 hits, 0 misses
```

Only the strong fit was tailored. The two postings that hit dealbreakers (hybrid and a
people-manager role; deep AWS and Kubernetes) were scored and logged, but not sent for
resume tailoring.

## Tracker rows (selected columns)

| Company | Title | Location | Fit (1-10) | Red Flags | Resume Tweaks | Status |
|---|---|---|---|---|---|---|
| Quillfeather Labs | Senior Application Security Engineer | Remote, US | 10 |  | • Summary: Application security engineer with 6 years in software security, the last 4 embedded with product teams. Rolled out SAST (Semgrep) in GitHub Actions … (5 edits, see note) | New |
| Brightmoor Health Systems | Product Security Engineer | Denver, CO | 3 | • Not fully remote: the posting is hybrid (Denver, CO)<br>• Not an individual-contributor role: seniority is manager | Not tailored: scored skip | New |
| Tessellate Cloud | Staff Cloud Security Engineer | Remote, US | 1 | • Requires 5+ years hands-on AWS experience, Deep Kubernetes security experience in production, which is on your do-not-claim list | Not tailored: scored skip | New |

## Notes, one per job

- [Quillfeather Labs: strong fit, 10/10](notes/quillfeather-labs-senior-application-security-engineer.md).
  Grounded resume edits with the fact IDs each one relies on, the extracted requirements, and the
  rule-by-rule score breakdown.
- [Brightmoor Health Systems: skip, 3/10](notes/brightmoor-health-systems-product-security-engineer.md).
  Every required skill is met, but the dealbreaker cap applies (hybrid in Denver, manages a team).
- [Tessellate Cloud: skip, 1/10](notes/tessellate-cloud-staff-cloud-security-engineer.md).
  AWS and Kubernetes requirements are blocked by the do-not-claim list, and it asks for 10+ years.
- [Guardrail demo](guardrail_demo.md). **Not a real model run:** the pipeline code with the model's
  replies replaced by a test fixture that invents experience, on a posting with a planted prompt
  injection. It shows the grounding check rejecting invented claims and the injection warning.
