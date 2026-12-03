"""Scrub secrets from text before it is printed or logged.

Error messages are the usual leak: requests puts the full URL, query string
included, into HTTPError messages, and Adzuna takes its key as a query
parameter. Everything printed from an exception goes through redact().
"""
from __future__ import annotations

import os
import re

SECRET_ENV_VARS = ("ANTHROPIC_API_KEY", "RAPIDAPI_KEY", "ADZUNA_APP_ID", "ADZUNA_APP_KEY")
MASK = "[REDACTED]"

# key=value pairs in URLs or messages whose name says they hold a credential
_SECRET_PARAM = re.compile(
    r"(?i)\b(app_key|app_id|api_key|apikey|key|token|access_token|secret|password)=([^&\s\"'<>]+)")
_ANTHROPIC_KEY = re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)


def redact(text: object) -> str:
    """Return str(text) with known secret values and credential-shaped strings masked."""
    s = str(text)
    for name in SECRET_ENV_VARS:
        value = os.environ.get(name, "")
        if len(value) >= 4:  # don't mask trivially short placeholder values everywhere
            s = s.replace(value, MASK)
    s = _PRIVATE_KEY.sub(MASK, s)
    s = _ANTHROPIC_KEY.sub(MASK, s)
    s = _SECRET_PARAM.sub(lambda m: f"{m.group(1)}={MASK}", s)
    return s
