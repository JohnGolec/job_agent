import requests

from redact import MASK, redact


def test_masks_values_of_secret_env_vars(monkeypatch):
    monkeypatch.setenv("RAPIDAPI_KEY", "abc123secretvalue")
    assert redact("header X-RapidAPI-Key: abc123secretvalue failed") == f"header X-RapidAPI-Key: {MASK} failed"


def test_masks_credential_query_params():
    url = "https://api.adzuna.com/v1/api/jobs/us/search/1?app_id=111&app_key=222&what=appsec"
    out = redact(f"400 Client Error: Bad Request for url: {url}")
    assert "111" not in out and "222" not in out
    assert "what=appsec" in out  # ordinary params survive


def test_masks_anthropic_keys_and_private_keys():
    text = ("key sk-ant-api03-AbCdEf123456_xyz and "
            "-----BEGIN PRIVATE KEY-----\nMIIEv...\n-----END PRIVATE KEY----- done")
    out = redact(text)
    assert "sk-ant-api03" not in out and "MIIEv" not in out
    assert out.endswith("done")


def test_accepts_exceptions():
    err = requests.HTTPError("Bad Request for url: https://x.example/?api_key=zzz")
    assert "zzz" not in redact(err)


def test_short_env_values_are_not_masked_everywhere(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "1")
    assert redact("page 1 of 10") == "page 1 of 10"
