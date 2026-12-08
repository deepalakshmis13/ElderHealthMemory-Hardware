"""Validation helpers shared by request schemas."""

import re

PHONE_RE = re.compile(r"^\+?[0-9][0-9 \-]{6,19}$")
PHONE_MESSAGE = "Enter a valid phone number, e.g. +91 98400 11223"


def collapse_spaces(value: str) -> str:
    return " ".join(value.split())


def required_text(value: str, label: str) -> str:
    value = collapse_spaces(value)
    if not value:
        raise ValueError(f"{label} is required")
    return value


def optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    value = collapse_spaces(value)
    return value or None


def validate_phone(value: str | None, *, required: bool = False) -> str | None:
    if value is None or not value.strip():
        if required:
            raise ValueError("Phone number is required")
        return None
    value = value.strip()
    if not PHONE_RE.match(value):
        raise ValueError(PHONE_MESSAGE)
    return value


def normalise_email(value: object) -> object:
    return value.strip().lower() if isinstance(value, str) else value
