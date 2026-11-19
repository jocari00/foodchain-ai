"""SageMaker entry point for the Ingredient BERT (C7): runs models/ingredient_bert/train.py in a training job.

Channels land under /opt/ml/input/data/<channel> (clean/ingredients.parquet -> DATA_DIR/clean/...), the model is
written to /opt/ml/model/ingredient_bert/ and uploaded by SageMaker when the job ends. Hyperparameters arrive as
command-line arguments (--epochs 3 ...) and go straight to train.py.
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
    """train.py logs the git commit; training images may not ship git. Add a stub then."""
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
    sys.argv = [str(HERE / "models" / "ingredient_bert" / "train.py"), *sys.argv[1:]]
    runpy.run_path(sys.argv[0], run_name="__main__")
    results = HERE / "docs" / "RESULTS.md"  # train.py rewrites the C7 row: keep it with the model
    if results.exists():
        (MODEL / "ingredient_bert").mkdir(parents=True, exist_ok=True)
        shutil.copy(results, MODEL / "ingredient_bert" / "RESULTS.md")


if __name__ == "__main__":
    main()
