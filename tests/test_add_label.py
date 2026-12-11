import sys
from types import SimpleNamespace

import pytest

import evals.add_label as al
from evals.labels import load_labels


def fake_get(payload):
    def get(url, params=None, timeout=None):
        get.urls.append(url)  # type: ignore[attr-defined]
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: payload)
    get.urls = []  # type: ignore[attr-defined]
    return get


def test_greenhouse():
    get = fake_get({"title": "AppSec Engineer", "company_name": "Acme", "location": {"name": "Remote - US"},
                    "content": "&lt;p&gt;Own &lt;b&gt;SAST&lt;/b&gt;.&lt;/p&gt;", "absolute_url": "https://x/1"})
    source, p = al.fetch_posting("https://boards.greenhouse.io/acme/jobs/123", get=get)
    assert source == "greenhouse" and p.company == "Acme" and p.remote and p.description == "Own\nSAST\n."
    assert get.urls == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs/123"]


def test_lever():
    uid = "0f5c2b1e-1111-2222-3333-444455556666"
    get = fake_get({"text": "Product Security", "categories": {"location": "Remote"}, "workplaceType": "remote",
                    "descriptionPlain": "About us.", "lists": [{"text": "Requirements", "content": "<li>Burp</li>"}],
                    "additionalPlain": "", "hostedUrl": "https://jobs.lever.co/acme/x"})
    source, p = al.fetch_posting(f"https://jobs.lever.co/acme/{uid}", get=get)
    assert source == "lever" and p.remote and "Requirements:\nBurp" in p.description


def test_ashby():
    uid = "0f5c2b1e-1111-2222-3333-444455556666"
    get = fake_get({"jobs": [{"id": uid, "title": "AI Security", "location": "US", "isRemote": True,
                              "descriptionPlain": "Red team agents.", "jobUrl": "u"}]})
    source, p = al.fetch_posting(f"https://jobs.ashbyhq.com/acme/{uid}", get=get)
    assert source == "ashby" and p.title == "AI Security" and p.remote


def test_ashby_posting_without_listed_pay():
    uid = "0f5c2b1e-1111-2222-3333-444455556666"
    get = fake_get({"jobs": [{"id": uid, "title": "AppSec", "location": "US", "isRemote": True, "descriptionPlain": "x",
                              "jobUrl": "u", "compensation": {"compensationTierSummary": None}}]})
    _, p = al.fetch_posting(f"https://jobs.ashbyhq.com/acme/{uid}", get=get)
    assert p.salary == ""


@pytest.mark.parametrize("url", ["https://www.linkedin.com/jobs/view/1", "https://boards.greenhouse.io/../jobs/1",
                                 "http://169.254.169.254/latest"])
def test_other_urls_are_refused(url):
    with pytest.raises(ValueError, match="Only Greenhouse, Lever and Ashby"):
        al.fetch_posting(url, get=fake_get({}))


def test_cli_with_description_file(tmp_path, monkeypatch):
    labels = tmp_path / "mine.jsonl"
    monkeypatch.setattr(al, "MY_LABELS", labels)
    desc = tmp_path / "d.txt"
    desc.write_text("Do AppSec things.", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["add_label", "--description-file", str(desc), "--title", "AppSec",
                                      "--company", "Acme Corp", "--location", "Remote", "--remote",
                                      "--verdict", "stretch", "--reason", "Mostly fits."])
    al.main()
    [item] = load_labels(labels)
    assert item.id == "acme-corp-1" and item.verdict == "stretch" and item.posting.remote
