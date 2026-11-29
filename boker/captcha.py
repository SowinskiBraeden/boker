#!/usr/bin/env python3
"""Signup bot protection: Cloudflare Turnstile plus a honeypot field.

Turnstile is enforced only when both TURNSTILE_SITE_KEY and
TURNSTILE_SECRET_KEY are configured, so development and tests run without
keys. When it is enforced, any verification error fails closed.
"""
from __future__ import annotations

import json
import logging
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import current_app, request

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
HONEYPOT_FIELD = "hp_ref"

logger = logging.getLogger(__name__)


def turnstile_enabled() -> bool:
    return bool(current_app.config.get("TURNSTILE_SITE_KEY") and current_app.config.get("TURNSTILE_SECRET_KEY"))


def honeypot_tripped() -> bool:
    return bool(request.form.get(HONEYPOT_FIELD, "").strip())


def _turnstile_siteverify(token: str) -> dict:
    payload = {"secret": current_app.config["TURNSTILE_SECRET_KEY"], "response": token}
    req = Request(
        TURNSTILE_VERIFY_URL,
        data=urlencode(payload).encode("utf-8"),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urlopen(req, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def captcha_passed() -> bool:
    if not turnstile_enabled():
        return True

    token = request.form.get("cf-turnstile-response", "").strip()
    if not token:
        return False

    try:
        result = _turnstile_siteverify(token)
    except (URLError, TimeoutError, ValueError, OSError):
        logger.warning("Turnstile verification request failed", exc_info=True)
        return False
    return bool(result.get("success"))
