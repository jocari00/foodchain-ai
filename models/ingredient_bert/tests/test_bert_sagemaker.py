"""Ingredient BERT SageMaker launcher: the request follows the Learner Lab rules (no AWS calls)."""

import io
import json
import os
import subprocess
import sys
import tarfile

import duckdb
import pandas as pd
import pytest

from models.ingredient_bert import sagemaker_job as job

URIS = {"clean": "s3://b/code/x-clean.manifest"}


def request(**kwargs):
    return job.build_request("b", "123456789012", "foodchain-ingredient-bert-1", "s3://b/code/x.tar.gz", URIS, **kwargs)


def test_request_uses_labrole_cpu_cap_and_no_spot():
    r = request()
    assert r["RoleArn"] == "arn:aws:iam::123456789012:role/LabRole"
    assert r["ResourceConfig"]["InstanceType"] == "ml.m5.xlarge"
    assert 0 < r["StoppingCondition"]["MaxRuntimeInSeconds"] <= 3600
    assert r["EnableManagedSpotTraining"] is False and "VpcConfig" not in r
    assert r["OutputDataConfig"]["S3OutputPath"].startswith("s3://b/models/")


def test_gpu_instances_and_a_too_long_cap_are_refused():
    for bad in ("ml.p3.2xlarge", "ml.g4dn.xlarge"):
        with pytest.raises(ValueError):
            request(instance_type=bad)
    with pytest.raises(ValueError):
        request(max_runtime=7200)
    with pytest.raises(ValueError):
        request(max_minutes=60)  # training must stop before the runtime cap, leaving time to evaluate and save
    assert request(instance_type="ml.c5.xlarge")["ResourceConfig"]["InstanceType"] == "ml.c5.xlarge"


def test_hyperparameters_reach_train_py_as_arguments():
    hp = request(epochs=2, max_minutes=30)["HyperParameters"]
    assert json.loads(hp["epochs"]) == 2 and json.loads(hp["max-minutes"]) == 30
    assert json.loads(hp["sagemaker_program"]) == "sagemaker_entry.py"


def test_input_is_the_ingredients_parquet_channel():
    assert job.manifest("b", "clean") == [{"prefix": "s3://b/clean/"}, "ingredients.parquet"]


def test_missing_inputs_names_the_absent_key():
    class FakeS3:
        def head_object(self, Bucket, Key):
            raise KeyError(Key)

    assert job.missing_inputs(FakeS3(), "b") == ["s3://b/clean/ingredients.parquet"]


def test_code_tarball_has_what_train_py_needs_and_no_tests_or_data():
    with tarfile.open(fileobj=io.BytesIO(job.build_code_tarball()), mode="r:gz") as tar:
        names = set(tar.getnames())
    for needed in ("sagemaker_entry.py", "requirements.txt", "models/__init__.py", "models/ingredient_bert/__init__.py",
                   "models/ingredient_bert/train.py", "models/ingredient_bert/prepare.py",
                   "models/ingredient_bert/evaluate.py", "data/storage.py", "docs/RESULTS.md"):
        assert needed in names, needed
    assert not any("tests" in n or n.endswith((".parquet", ".joblib", ".safetensors")) for n in names)


def test_entry_point_end_to_end_with_tiny_settings(tmp_path):
    """Extract the tarball and run sagemaker_entry.py as the job would (temp input and model folders)."""
    pytest.importorskip("transformers")
    code, inputs, model = tmp_path / "code", tmp_path / "input", tmp_path / "model"
    (inputs / "clean").mkdir(parents=True)
    model.mkdir()
    with tarfile.open(fileobj=io.BytesIO(job.build_code_tarball()), mode="r:gz") as tar:
        tar.extractall(code)
    templates = [["en:sugar", "en:cocoa", "en:milk"], ["en:wheat-flour", "en:water", "en:salt"]]
    rows = [{"code": str(1000 + i), "idx": j, "ingredient_id": t, "text_norm": t}
            for i in range(300) for j, t in enumerate(templates[i % 2])]
    con = duckdb.connect()
    con.register("frame", pd.DataFrame(rows))
    con.sql(f"COPY frame TO '{(inputs / 'clean' / 'ingredients.parquet').as_posix()}' (FORMAT PARQUET)")
    env = {**os.environ, "SM_INPUT_DATA_DIR": str(inputs), "SM_MODEL_DIR": str(model),
           "MLFLOW_TRACKING_URI": f"file:{tmp_path / 'mlruns'}"}
    run = subprocess.run([sys.executable, str(code / "sagemaker_entry.py"), "--epochs", "1", "--hidden", "32",
                          "--layers", "1", "--heads", "2", "--min-count", "1", "--max-len", "16"],
                         cwd=code, env=env, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
    for name in ("config.json", "vocab.json", "metrics.json", "RESULTS.md"):
        assert (model / "ingredient_bert" / name).exists(), name
