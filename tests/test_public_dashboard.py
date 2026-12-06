import json

import pytest

from codeforge.public_dashboard import build


def test_public_dashboard_exports_only_public_artifacts(tmp_path):
    output = tmp_path / "site"
    build(output)

    status = json.loads((output / "status.json").read_text())
    click = next(task for task in status["tasks"] if task["slug"] == "custom-help-section-ordering")
    assert click["status"] == "validated"
    assert click["validation"]["harbor"]["harbor_oracle"]["reward"] == 1.0
    assert all(set(gate) == {"name", "passed"} for gate in click["validation"]["gates"])
    assert (output / "instructions/click/custom-help-section-ordering/instruction.md").is_file()
    assert {path.name for path in output.iterdir()} == {
        "index.html", "app.js", "styles.css", "status.json", "instructions", "vercel.json",
    }
    assert all(path.name == "instruction.md" for path in (output / "instructions").rglob("*") if path.is_file())

    with pytest.raises(ValueError, match="must be empty"):
        build(output)
