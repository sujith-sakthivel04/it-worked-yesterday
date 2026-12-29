"""Opt-in full case through real FastAPI and the two installed Pydantic pins."""

import json
import os
from pathlib import Path
import shutil
import subprocess
from time import monotonic

import pytest

from gate2 import case, fixtures, run
from gate2.test_case import FakeFly, setup_case


@pytest.mark.skipif(os.environ.get("IWY_GATE2_REAL") != "1", reason="set IWY_GATE2_REAL=1 for the two-interpreter smoke test")
def test_complete_real_app_case(tmp_path):
    root = run.REPO
    python = {
        "1.10.27": os.environ.get("IWY_GATE2_PYTHON_V1", str(root / ".venv-gate2-v1/Scripts/python.exe")),
        "2.14.4": os.environ.get("IWY_GATE2_PYTHON_V2", str(root / ".venv-gate2/Scripts/python.exe")),
    }
    assert all(Path(executable).exists() for executable in python.values())

    def invoke(folder, pin, verb, value, timeout=90):
        result = subprocess.run([python[pin], "-B", "-m", "gate2.trial", verb, value], cwd=folder,
                                capture_output=True, check=True, timeout=timeout)
        return json.loads(result.stdout)

    destinations = {}
    for index, name in enumerate(fixtures.CHECKPOINTS):
        target = destinations[name] = tmp_path / name
        for file in run.PATIENT_FILES:
            path = target / file
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / file, path)
        info = invoke(target, fixtures.VERSIONS[index], "checkpoint", str(index))
        assert info["pydantic"] == fixtures.VERSIONS[index] and info["checkpoint"] == name

    def execute(checkpoint, verb, argument):
        probe = tmp_path / "local-probe"
        if probe.exists():
            shutil.rmtree(probe)
        shutil.copytree(destinations[checkpoint], probe)
        pin = fixtures.VERSIONS[fixtures.CHECKPOINTS.index(checkpoint)]
        return invoke(probe, pin, verb, argument)

    started = monotonic()
    worker, fly, _, _ = setup_case(tmp_path, fly=FakeFly(execute=execute))
    result = worker.run()
    assert case.qualified(result), result
    assert result["closed_metrics"] == {"forks": 6, "resets": 5, "runs": 39} and not fly.idle
    print(f"Local Gate 2 case: {monotonic() - started:.2f}s with FastAPI 0.119.1 and both real Pydantic pins.")
