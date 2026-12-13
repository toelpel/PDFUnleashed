import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).parent / "fixtures"))


@pytest.fixture(scope="session")
def fixtures(tmp_path_factory) -> Path:
    import build_fixtures

    return build_fixtures.build_all(tmp_path_factory.mktemp("pdf"))


@pytest.fixture(scope="session", autouse=True)
def _record_texts(request):
    """With PDFUNLEASHED_I18N_RECORD set, write down every text asked for (scripts/i18n.py)."""
    from pdfunleashed.ui import i18n

    if i18n.recording() is None:
        yield
        return
    qapp = request.getfixturevalue("qapp")
    from pdfunleashed.ui.boot import Translator

    translator = Translator(qapp, record=i18n.recording())
    qapp.installTranslator(translator)
    yield
    qapp.removeTranslator(translator)
