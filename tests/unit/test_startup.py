import subprocess
import sys


def test_helper_processes_do_not_load_the_window():
    """The PDF worker and text recognition start by running ``pdfunleashed.app`` again
    (multiprocessing «spawn»). Whatever it imports, every helper loads too: Qt and the
    whole interface would cost each of them about 0.4 s and 25 MB."""
    probe = (
        "import runpy, sys;"
        "runpy.run_module('pdfunleashed.app', run_name='__mp_main__', alter_sys=True);"
        "print(sorted(m for m in sys.modules if m.startswith(('PySide6', 'pdfunleashed.ui'))))"
    )
    out = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
