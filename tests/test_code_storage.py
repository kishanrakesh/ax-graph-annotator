"""No study code is left in the browser after Switch code or withdrawal (Sol's audit of the launch fixes, 20 Dec 2026).

The practice checkpoints' storage keys hold the code (app/guided_walk.js), and the code alone can resume study work.
Switch code and withdrawal now remove them, and the page list keeps only the current code's. tests/js/code_storage.cjs.
"""
import subprocess
from pathlib import Path

import playwright

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / "driver" / "node"


def test_switch_code_and_withdrawal_leave_no_code_in_the_browser():
    result = subprocess.run([str(NODE), str(REPO / "tests/js/code_storage.cjs"), str(REPO)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "code storage ok"
