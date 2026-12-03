import pytest

from grounding import Grounder, Keyword, Suggestion, load_lexicon, mentions, numbers_in


def sug(text, fact_ids=("harborline-semgrep",), skills=(), rationale="fits the posting", section="Experience"):
    return Suggestion(section=section, resume_text=text, rationale=rationale,
                      fact_ids=list(fact_ids), skills_mentioned=list(skills))


@pytest.fixture
def g(facts):
    return Grounder(facts)


def test_grounded_suggestion_passes(g):
    s = sug("Rolled out Semgrep in GitHub Actions across 140 repositories; high-severity findings fell 60%.",
            skills=["Semgrep", "GitHub Actions"])
    assert g.check_suggestion(s) is None


@pytest.mark.parametrize("fact_ids, expected", [
    ((), "cites no facts"),
    (("made-up-fact",), "cites unknown fact id(s): made-up-fact"),
    (("harborline-semgrep", "nope"), "cites unknown fact id(s): nope"),
])
def test_citation_rules(g, fact_ids, expected):
    assert g.check_suggestion(sug("Led secure code review.", fact_ids=fact_ids)) == expected


@pytest.mark.parametrize("text", [
    "Secured Kubernetes workloads.",
    "Hardened k8s clusters.",
    "Deployed services to Amazon EKS.",
    "Found critical bugs on HackerOne.",
])
def test_do_not_claim_in_resume_text(g, text):
    assert "do-not-claim" in g.check_suggestion(sug(text))


def test_do_not_claim_in_rationale_or_skills_list_also_rejected(g):
    assert "do-not-claim term 'AWS'" in g.check_suggestion(sug("Led secure code review.", rationale="Shows AWS depth"))
    assert "do-not-claim term 'bug bounty'" in g.check_suggestion(
        sug("Led secure code review.", skills=["bug bounty"]))


def test_unknown_skill_found_by_lexicon_scan(g):
    # The model didn't declare Terraform in skills_mentioned, but the scan finds it.
    assert g.check_suggestion(sug("Wrote Terraform guardrails.")) == \
        "mentions 'Terraform', which is not in the facts file"


def test_unknown_skill_declared_by_model(g):
    # Not in the lexicon, but the model said it named it.
    assert g.check_suggestion(sug("Wrote detections.", skills=["Panther"])) == \
        "mentions 'Panther', which is not in the facts file"


def test_skill_covered_by_alias_or_experience_text(g):
    assert g.check_suggestion(sug("Go and Python secure code review", fact_ids=["harborline-code-review"],
                                  skills=["Golang", "Python"])) is None
    # Flask only appears inside an experience entry, which counts as backing.
    assert g.check_suggestion(sug("Built Flask APIs", fact_ids=["larkspur-swe"], skills=["Flask"])) is None


@pytest.mark.parametrize("text, bad", [
    ("Rolled out Semgrep across 300 repositories.", "300"),
    ("Cut high-severity findings by 85%.", "85"),
    ("Rolled out Semgrep across 140 repositories, cutting findings 75%.", "75"),
])
def test_numbers_must_come_from_cited_facts(g, text, bad):
    assert g.check_suggestion(sug(text)) == f"states number(s) {bad} not found in the cited facts"


def test_numbers_inside_names_and_dates_are_fine(g):
    assert g.check_suggestion(sug("Applied the OWASP Top 10 for LLM Applications to an LLM assistant.",
                                  fact_ids=["harborline-llm-security", "skill-owasp-llm"])) is None
    assert g.check_suggestion(sug("Harborline Payments, 2022–present: Semgrep rollout across 140 repos.")) is None


def test_number_from_uncited_fact_is_rejected(g):
    # 25 is true (harborline-threat-models) but not in the fact this suggestion cites.
    assert "25" in g.check_suggestion(sug("Ran 25 threat models.", fact_ids=["harborline-code-review"]))


def test_keyword_rules(g):
    assert g.check_keyword(Keyword(term="Semgrep", fact_ids=["tool-semgrep"])) is None
    assert g.check_keyword(Keyword(term="Kubernetes", fact_ids=["tool-docker"])) == \
        "is do-not-claim term 'Kubernetes'"
    assert g.check_keyword(Keyword(term="Terraform", fact_ids=["tool-gcp"])) == \
        "'Terraform' is not in the facts file"
    assert g.check_keyword(Keyword(term="CodeQL", fact_ids=[])) == "cites no facts"


def test_matching_helpers():
    assert mentions("Uses C++ daily", "C++") and not mentions("Uses C daily", "C++")
    assert mentions("CI/CD pipelines", "CI/CD")
    assert not mentions("AWSome", "AWS")
    lex = load_lexicon()
    assert "Go" in lex.found_in("Python and Go services")
    assert "Go" not in lex.found_in("go beyond the basics")
    assert numbers_in("1,200 repos, 60% fewer, v2.5.") == {"1200", "60", "2.5"}


def test_invented_experience_is_rejected_and_only_grounded_items_survive(g, invented_output):
    res = g.check(invented_output)
    kept = [s.resume_text for s in res.suggestions]
    assert len(kept) == 2
    assert kept[0].startswith("Rolled out Semgrep in GitHub Actions across 140")
    assert kept[1].startswith("Ran STRIDE threat models for 25+")
    assert [k.term for k in res.keywords] == ["Semgrep"]
    reasons = {(r.kind, r.index): r.reason for r in res.rejected}
    assert reasons == {
        ("suggestion", 2): "mentions do-not-claim term 'Kubernetes'",
        ("suggestion", 3): "cites no facts",
        ("suggestion", 4): "cites unknown fact id(s): harborline-red-team",
        ("suggestion", 5): "mentions 'Terraform', which is not in the facts file",
        ("suggestion", 6): "states number(s) 300, 85 not found in the cited facts",
        ("suggestion", 8): "mentions do-not-claim term 'bug bounty'",
        ("keyword", 2): "is do-not-claim term 'Kubernetes'",
        ("keyword", 3): "'Terraform' is not in the facts file",
        ("keyword", 4): "cites no facts",
    }


def test_compound_skill_names_are_backed_by_their_parts(g):
    # Seen in a live run: the model listed name and alias together as one skill.
    s = sug("Hold the GIAC Web Application Penetration Tester (GWAPT) certification.",
            fact_ids=["cert-gwapt"], skills=["GIAC Web Application Penetration Tester (GWAPT)"])
    assert g.check_suggestion(s) is None
    assert g.check_suggestion(sug("Python/Go code review", fact_ids=["harborline-code-review"],
                                  skills=["Python/Go"])) is None
    # ...but every part must be backed.
    assert "not in the facts file" in g.check_suggestion(
        sug("Python and Rust code review", fact_ids=["harborline-code-review"], skills=["Python and Rust"]))
