"""Language tags as PDF documents carry them (BCP 47), such as de-CH."""

from __future__ import annotations

import re

_TAG = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{1,8})*$")
# offered first; any other valid tag may be typed
LANGUAGES = ("de-CH", "de-DE", "de-AT", "fr-CH", "fr-FR", "it-CH", "it-IT", "rm-CH", "en-GB",
             "en-US")  # fmt: skip


def valid(tag: str) -> bool:
    return bool(_TAG.match(tag))
