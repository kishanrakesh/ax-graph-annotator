import subprocess
from pathlib import Path
import pytest
import playwright

REPO = Path(__file__).resolve().parents[1]
NODE = Path(playwright.__file__).parent / 'driver' / 'node'


@pytest.mark.parametrize('scenario', ['saved', 'lost'])
def test_optional_review_client_saves_and_reports_failure(scenario):
    subprocess.run([str(NODE), str(REPO / 'tests/js/optional_review.cjs'),
                    str(REPO / 'app/optional_review.js'), scenario], check=True, capture_output=True)
