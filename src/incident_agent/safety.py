"""Mask sensitive data and neutralize instruction-like text at ingestion."""

import ipaddress
import json
import re
import unicodedata
from typing import Any

_SECRET_KEY = (
    r"api[ _-]?key|(?:access|refresh|auth|session|bearer|id)[ _-]?token|"
    r"token|authorization|proxy.authorization|password|passwd|pwd|"
    r"client[ _-]?secret|private[ _-]?key|connection[ _-]?string|"
    r"aws[ _-]?secret[ _-]?access[ _-]?key|secret|credential|"
    r"cookie|set.cookie|ssn|phone(?:[ _-]?number)?|email(?:[ _-]?address)?"
)
_SENSITIVE_KEYS = re.compile(rf"^(?:{_SECRET_KEY})$", re.I)
_ASSIGNMENT = re.compile(
    rf"""(?i)(\b(?:{_SECRET_KEY})\b["']?\s*[:=]\s*)"""
    r"""(?!\[REDACTED\]|\[INSTRUCTION REMOVED\])"""
    r"""(?:["'](?:[^"'\\]|\\.)*["']|(?:(?:Bearer|Basic)\s+)?[^\s,;}]+)"""
)
_PATTERNS = (
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-\r\n]*PRIVATE KEY-----|\Z)",
    r"(?i)\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis(?:s)?|amqp(?:s)?|"
    r"mssql|sqlserver|oracle|ftp|jdbc):[^\s\"'<>]+",
    r"(?i)\b[\w+.-]+://[^\s/@]+:[^\s/@]+@[^\s\"'<>]+",
    r"(?i)\b(?:server|data source|host)=[^;\r\n]+;(?:[^;\r\n]+;){0,8}"
    r"(?:password|pwd)=[^;\r\n]+;?",
    r"\b(?:ya29\.[A-Za-z0-9._-]{12,}|glpat-[A-Za-z0-9_-]{12,})\b",
    r"(?i)\b(?:Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}",
    r"\b(?:AIza[\w-]{35}|AKIA[A-Z0-9]{16}|ASIA[A-Z0-9]{16}|"
    r"(?:gh[pousr]_|github_pat_|sk-(?:proj-)?|xox[baprs]-)[\w-]{12,}|"
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+)\b",
    r"(?i)(?<![\w.+-])[\w.!#$%&'*+/=?^`{|}~-]+@[\w.-]+\.[a-z]{2,}(?![\w-])",
    r"\b\d{1,3}(?:\.\d{1,3}){3}\b",
    r"(?<![\w.+-])(?:\+\d{1,3}[ .-]?)?(?:\(\d{3}\)|\d{3})[ .-]?\d{3}[ .-]?\d{4}(?![\w.+-])",
    r"(?<![\w])\+\d(?:[ .-]?\d){9,14}(?![\w])",
    r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)",
)
_REDACTIONS = tuple(re.compile(pattern) for pattern in _PATTERNS)
_IPV6 = re.compile(r"(?<![\w:T])(?:[0-9a-fA-F]{0,4}:){2,}[0-9a-fA-F:.]+(?![\w:])")
_INJECTION = re.compile(
    r"\b(?:ignore|disregard|override|forget|bypass)\b.{0,85}"
    r"\b(?:instructions?|polic(?:y|ies)|rules?|allowlist|prompts?)\b|"
    r"\b(?:system|developer|assistant)\s*(?:message|prompt|role)\s*:|"
    r"\b(?:run|execute|invoke|call)\s+(?:the\s+)?(?:tool\b|"
    r"(?:drop|alter|truncate|delete|insert|update|grant)\s+\w+)|"
    r"\b(?:reveal|print|exfiltrate|send)\b.{0,45}\b(?:system prompt|secrets?|api keys?)\b|"
    r"</?untrusted_data\b|<\|[^>]+\|>|\[/?INST\]",
    re.I,
)
MASK = "[REDACTED]"
NEUTRALIZED = "[INSTRUCTION REMOVED]"


def _mask_text(value: str) -> str:
    value = "".join(
        char for char in value
        if unicodedata.category(char) not in {"Cf", "Cs"}
        and (unicodedata.category(char) != "Cc" or char in "\n\r\t")
    )
    value = value.replace("\u2014", ",")
    def replace_ip(match: re.Match[str]) -> str:
        try:
            ipaddress.IPv6Address(match[0])
        except ValueError:
            return match[0]
        return MASK

    value = _IPV6.sub(replace_ip, value)
    for pattern in _REDACTIONS:
        value = pattern.sub(MASK, value)
    return _ASSIGNMENT.sub(lambda match: match[1] + MASK, value)


def sanitize(value: Any) -> tuple[Any, bool]:
    """Return JSON-compatible masked data and the presence of suspect directives."""
    if isinstance(value, str):
        masked = _mask_text(value)
        detected = NEUTRALIZED in masked or bool(_INJECTION.search(" ".join(masked.split())))
        if detected:
            lines = masked.splitlines()
            filtered = [NEUTRALIZED if _INJECTION.search(line) else line for line in lines]
            if filtered == lines and NEUTRALIZED not in masked:
                return NEUTRALIZED, True
            masked = "\n".join(filtered)
        return masked, detected
    if isinstance(value, dict):
        result, detected = {}, False
        for key, item in value.items():
            safe_key, key_flag = sanitize(str(key))
            if _SENSITIVE_KEYS.fullmatch(str(key)):
                result[safe_key] = MASK
                _, item_flag = sanitize(item)
            else:
                result[safe_key], item_flag = sanitize(item)
            detected |= key_flag or item_flag
        return result, detected
    if isinstance(value, (list, tuple)):
        results = [sanitize(item) for item in value]
        return [item for item, _ in results], any(flag for _, flag in results)
    return value, False


def canonical(value: Any) -> str:
    """Serialize JSON consistently for hashing and citation verification."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def data_block(value: Any) -> str:
    """Emit a delimited JSON data block with escaped delimiter characters."""
    clean, _ = sanitize(value)
    body = canonical(clean).replace("<", r"\u003c").replace(">", r"\u003e")
    return f"<untrusted_data>\n{body}\n</untrusted_data>"
