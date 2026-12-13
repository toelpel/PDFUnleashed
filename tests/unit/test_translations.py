"""The catalogues of French, Italian and English against the texts in the code."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import i18n as tool

from pdfunleashed.ui import i18n


@pytest.fixture(scope="module")
def texts():
    found, _loose = tool.collect_code()
    return found


@pytest.mark.parametrize("code", tool.LANGUAGES)
def test_every_text_in_the_code_is_translated(texts, code):
    catalogue = i18n.catalogue(code)
    missing = sorted(t for t in texts if t not in catalogue)
    assert not missing, f"{len(missing)} missing, run scripts/i18n.py: {missing[:5]}"


@pytest.mark.parametrize("code", tool.LANGUAGES)
def test_translations_keep_placeholders_keys_and_dots(code):
    wrong = [(c, s, tool.problems(s, t)) for (c, s), t in i18n.catalogue(code).items()
             if tool.problems(s, t)]  # fmt: skip
    assert not wrong, wrong[:5]


def test_problems_are_found():
    assert tool.problems("{0} Seiten", "pages") == ["placeholders"]
    assert tool.problems("&Datei", "File") == ["accelerator"]
    assert tool.problems("Öffnen …", "Open") == ["ellipsis"]
    assert tool.problems("Gruss", "Gruß") == ["ß"]
    assert tool.problems("{0} von {1}", "{1} of {0}") == []


def test_german_needs_no_catalogue():
    assert i18n.catalogue("de") == {}
    assert i18n.choose("it") == "it" and i18n.choose("xx") in i18n.LANGUAGES
