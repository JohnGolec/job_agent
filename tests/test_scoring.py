import copy
import random

import pytest
from conftest import CLEAN_EXTRACTION

from extraction import PostingRequirements
from scoring import DEFAULT_WEIGHTS, score_fit


def reqs(**changes):
    d = copy.deepcopy(CLEAN_EXTRACTION)
    d.update(changes)
    return PostingRequirements.model_validate(d)


def status(result, text):
    return next(i for i in result.items if i.text == text)


# ---- determinism ----

def test_same_input_same_result(facts):
    results = [score_fit(reqs(), facts) for _ in range(5)]
    assert all(r == results[0] for r in results)


def test_order_of_listed_skills_does_not_change_the_score(facts):
    base = score_fit(reqs(required_skills=["Python", "Terraform", "Burp Suite", "Kubernetes"]), facts)
    rng = random.Random(0)
    for _ in range(10):
        skills = ["Python", "Terraform", "Burp Suite", "Kubernetes"]
        rng.shuffle(skills)
        r = score_fit(reqs(required_skills=skills), facts)
        assert (r.score, r.verdict) == (base.score, base.verdict)


def test_rule_effects_add_up_to_the_score(facts):
    for r in (score_fit(reqs(), facts),
              score_fit(reqs(remote_policy="hybrid", seniority="staff", required_skills=["Kubernetes", "AWS"]), facts),
              score_fit(reqs(required_skills=["Terraform", "Kubernetes", "AWS", "EKS"], preferred_skills=[]), facts)):
        assert round(sum(x.effect for x in r.rules), 1) == r.score


# ---- the rules ----

def test_full_match_is_a_strong_fit(facts):
    r = score_fit(reqs(), facts)
    assert r.score == 10.0 and r.verdict == "strong_fit" and r.red_flags == ()
    assert [x.rule for x in r.rules] == ["base"]


@pytest.mark.parametrize("change, flag", [
    ({"remote_policy": "hybrid"}, "Not fully remote"),
    ({"remote_policy": "onsite"}, "Not fully remote"),
    ({"seniority": "manager"}, "Not an individual-contributor role"),
    ({"seniority": "director"}, "Not an individual-contributor role"),
])
def test_dealbreakers_cap_the_score(facts, change, flag):
    r = score_fit(reqs(**change), facts)
    assert r.score == 3.0 and r.verdict == "skip"
    assert any(x.rule == "dealbreaker cap" for x in r.rules)
    assert any(f.startswith(flag) for f in r.red_flags)


def test_do_not_claim_requirement_is_blocked_and_penalized(facts):
    r = score_fit(reqs(required_skills=["Python", "Kubernetes security in production", "5+ years with AWS"]), facts)
    assert status(r, "Kubernetes security in production").status == "blocked"
    assert status(r, "5+ years with AWS").status == "blocked"
    rule = next(x for x in r.rules if x.rule == "do-not-claim requirements")
    assert rule.effect == -3.0
    assert any("do-not-claim" in f for f in r.red_flags)


def test_years_requirement_uses_years_experience(facts):
    r = score_fit(reqs(required_skills=["10+ years in security engineering", "5+ years in application security"]), facts)
    assert status(r, "10+ years in security engineering").status == "missing"
    assert "you have 6" in status(r, "10+ years in security engineering").reason
    assert status(r, "5+ years in application security").status == "met"
    # Without years_experience in the facts, the years part isn't checked at all.
    no_years = facts.model_copy(update={"years_experience": None})
    r2 = score_fit(reqs(required_skills=["10+ years in security engineering"]), no_years)
    assert "years" not in status(r2, "10+ years in security engineering").reason


def test_named_tools_met_partial_missing(facts):
    r = score_fit(reqs(required_skills=["Burp Suite", "Python and Terraform", "Terraform at scale"]), facts)
    assert status(r, "Burp Suite").status == "met"
    assert status(r, "Python and Terraform").status == "partial"
    assert status(r, "Terraform at scale").status == "missing"


def test_word_overlap_for_requirements_naming_no_tool(facts):
    r = score_fit(reqs(required_skills=["Triage penetration test findings with engineering teams",
                                        "Quantum cryptanalysis research"]), facts)
    assert status(r, "Triage penetration test findings with engineering teams").status == "met"
    assert status(r, "Quantum cryptanalysis research").status == "missing"


def test_go_is_case_sensitive(facts):
    r = score_fit(reqs(required_skills=["go-to-market partnership"]), facts)
    assert "Go" not in status(r, "go-to-market partnership").reason


def test_seniority_and_remote_and_salary_adjustments(facts):
    r = score_fit(reqs(seniority="staff"), facts)
    assert next(x for x in r.rules if x.rule == "seniority").effect == -1.0 and r.score == 9.0
    r = score_fit(reqs(remote_policy="unspecified"), facts)
    assert next(x for x in r.rules if x.rule == "remote policy unstated").effect == -0.5
    r = score_fit(reqs(), facts, {"min_salary": 200000})
    assert next(x for x in r.rules if x.rule == "pay below floor").effect == -1.0
    assert any("below your floor" in f for f in r.red_flags)


def test_no_listed_requirements_is_neutral(facts):
    r = score_fit(reqs(required_skills=[], preferred_skills=[]), facts)
    assert r.score == 5.5 and r.verdict == "stretch"


def test_score_is_clamped_to_1(facts):
    r = score_fit(reqs(required_skills=["Kubernetes", "AWS", "EKS", "Helm", "HackerOne"], preferred_skills=[]), facts)
    assert r.score == 1.0 and any(x.rule == "clamp to 1-10" for x in r.rules)


# ---- weights come from config ----

def test_weights_change_the_score(facts):
    mixed = reqs(required_skills=["Python"], preferred_skills=["Terraform"])
    default = score_fit(mixed, facts)
    req_only = score_fit(mixed, facts, {"weights": {"required": 1.0, "preferred": 0.0}})
    assert default.score == 8.2 and req_only.score == 10.0


def test_partial_override_keeps_other_defaults(facts):
    r = score_fit(reqs(remote_policy="hybrid"), facts, {"dealbreaker_cap": 4})
    assert r.score == 4.0
    assert DEFAULT_WEIGHTS["dealbreaker_cap"] == 3.0  # defaults not mutated


def test_hybrid_allowed_when_not_a_dealbreaker(facts):
    r = score_fit(reqs(remote_policy="hybrid"), facts, {"dealbreakers": {"remote_policy": ["onsite"]}})
    assert r.verdict == "strong_fit"
    assert r.red_flags == ()


# ---- generic requirements ----

GENERIC = ["Excellent communication and collaboration skills", "Comfort working with ambiguity",
           "Proactive approach to solving complex security challenges"]


def test_generic_requirements_are_ignored_and_left_out_of_coverage(facts):
    plain = score_fit(reqs(required_skills=["Python"]), facts)
    with_generic = score_fit(reqs(required_skills=["Python", *GENERIC]), facts)
    for g in GENERIC:
        assert status(with_generic, g).status == "ignored"
    assert with_generic.score == plain.score
    assert "3 ignored" in with_generic.rules[0].detail
    assert sum(r.effect for r in with_generic.rules) == pytest.approx(with_generic.score, abs=0.05)


def test_generic_wording_around_a_real_skill_is_still_scored(facts):
    r = score_fit(reqs(required_skills=["Communicating Kubernetes risk", "Python collaboration tooling",
                                        "5+ years of cross-team collaboration"]), facts)
    assert status(r, "Communicating Kubernetes risk").status == "blocked"
    assert status(r, "Python collaboration tooling").status == "met"
    assert status(r, "5+ years of cross-team collaboration").status != "ignored"


def test_all_generic_counts_as_none_listed(facts):
    r = score_fit(reqs(required_skills=GENERIC), facts)
    assert "none listed" in r.rules[0].detail


def test_ignoring_generic_requirements_can_be_turned_off(facts):
    r = score_fit(reqs(required_skills=["Python", *GENERIC]), facts, {"ignore_generic": False})
    assert all(status(r, g).status != "ignored" for g in GENERIC)
