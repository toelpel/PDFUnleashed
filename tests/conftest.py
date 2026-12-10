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
