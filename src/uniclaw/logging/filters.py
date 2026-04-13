"""Log filters to prevent sensitive data from appearing in log output."""

import logging
import re

# Patterns that look like secrets/tokens
_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),              # Anthropic keys
    re.compile(r"gAAAAAB[A-Za-z0-9_=-]{50,}"),              # Fernet tokens
    re.compile(r"(?i)(rmtoken\s*[:=]\s*)[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)(sid\s*[:=]\s*)[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)otp[\s_-]*(?:code)?[\s:=]+\d{4,8}"),   # OTP codes
    re.compile(r'(?i)"?password"?\s*[:=]\s*"?[^\s",}{]{3,}"?'),  # Password values
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9_.~+/=-]{20,}"),   # Bearer tokens
    re.compile(r"(?i)(api[_-]?key\s*[:=]\s*)[A-Za-z0-9_-]{10,}"),  # API keys
    # JSON-encoded secrets (e.g. {"password": "secret"} or {"token": "abc"})
    re.compile(r'(?i)"(password|token|secret|api_key|apikey|access_token|refresh_token|client_secret)"\s*:\s*"[^"]{3,}"'),
]

_REDACTED = "***REDACTED***"


class RedactSecretsFilter(logging.Filter):
    """Scrub sensitive patterns from log messages before they hit output."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            for pattern in _SECRET_PATTERNS:
                record.msg = pattern.sub(_REDACTED, record.msg)
        if record.args and isinstance(record.args, tuple):
            new_args = []
            for arg in record.args:
                if isinstance(arg, str):
                    for pattern in _SECRET_PATTERNS:
                        arg = pattern.sub(_REDACTED, arg)
                new_args.append(arg)
            record.args = tuple(new_args)
        return True
