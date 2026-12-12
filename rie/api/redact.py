"""Scrubs secrets and raw PII from logs. Applied to every rie/uvicorn logger."""
import logging
import re

PATTERNS = [
    (re.compile(r"(?i)(authorization:\s*bearer\s+)\S+"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]+"), "Bearer [REDACTED]"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]+"), "[REDACTED_GOOGLE_ACCESS_TOKEN]"),
    (re.compile(r"\b1//[A-Za-z0-9._-]+"), "[REDACTED_GOOGLE_REFRESH_TOKEN]"),
    (re.compile(r"\bpat-[a-z0-9]{2,4}-[A-Za-z0-9-]{8,}"), "[REDACTED_HUBSPOT_TOKEN]"),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_-]+"), "[REDACTED_CLIENT_SECRET]"),
    (re.compile(r"(?i)\b(client_secret|refresh_token|access_token|developer[-_]token|code|token)=([^&\s]+)"), r"\1=[REDACTED]"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:EAIaIQ|Cj0K|Cj0KCQ)[A-Za-z0-9_-]{6,}"), "[REDACTED_CLICK_ID]"),
    (re.compile(r"\+?\d[\d\s().-]{8,}\d"), "[REDACTED_PHONE]"),
]


def redact(text: str) -> str:
    for pat, rep in PATTERNS:
        text = pat.sub(rep, text)
    return text


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        record.msg, record.args = redact(msg), None
        return True


def install(loggers=("rie", "rie.api", "rie.connectors", "uvicorn", "uvicorn.access", "uvicorn.error", "httpx")):
    f = RedactingFilter()
    for name in loggers:
        lg = logging.getLogger(name)
        if not any(isinstance(x, RedactingFilter) for x in lg.filters):
            lg.addFilter(f)
        for h in lg.handlers:
            if not any(isinstance(x, RedactingFilter) for x in h.filters):
                h.addFilter(f)
