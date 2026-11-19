"""SageMaker entry point for the C1 linker: runs models/linker/train.py unchanged inside a training job.

SageMaker mounts the input channels under /opt/ml/input/data/<channel> and uploads /opt/ml/model when the job
ends, so this script only points DATA_DIR and MODELS_DIR there and calls train.py:

    /opt/ml/input/data/features/linker_train.parquet      -> DATA_DIR/features/...
    /opt/ml/input/data/clean/unique_ingredients.parquet   -> DATA_DIR/clean/...
    /opt/ml/model/linker/classifier.joblib                <- MODELS_DIR/linker/

The launcher (sagemaker_job.py) puts this file at the root of the code tarball, next to models/ and data/.
"""

import os
import runpy
import shutil
import stat
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INPUT = Path(os.getenv("SM_INPUT_DATA_DIR", "/opt/ml/input/data"))
MODEL = Path(os.getenv("SM_MODEL_DIR", "/opt/ml/model"))


def ensure_git():
    """train.py logs the git commit with `git rev-parse`; training images may not ship git. Add a stub then."""
    if shutil.which("git"):
        return
    stub_dir = Path(tempfile.mkdtemp())
    stub = stub_dir / "git"
    stub.write_text("#!/bin/sh\necho unknown\n")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    os.environ["PATH"] = f"{stub_dir}{os.pathsep}{os.environ['PATH']}"


def main():
    os.environ["DATA_DIR"] = str(INPUT)
    os.environ["MODELS_DIR"] = str(MODEL)
    os.environ.setdefault("MLFLOW_TRACKING_URI", f"file:{tempfile.gettempdir()}/mlruns")
    ensure_git()
    sys.path.insert(0, str(HERE))
    runpy.run_path(str(HERE / "models" / "linker" / "train.py"), run_name="__main__")
    results = HERE / "docs" / "RESULTS.md"  # train.py rewrites the C1 row: keep it with the model
    if results.exists():
        shutil.copy(results, MODEL / "linker" / "RESULTS.md")


if __name__ == "__main__":
    main()
