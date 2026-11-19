"""SageMaker launcher for the linker: the request follows the Learner Lab rules (no AWS calls)."""

import io
import json
import tarfile

import pytest

from models.linker import sagemaker_job as job

URIS = {c: f"s3://b/code/x-{c}.manifest" for c in job.INPUT_FILES}


def request(**kwargs):
    return job.build_request("b", "123456789012", "foodchain-linker-1", "s3://b/code/x.tar.gz", URIS, **kwargs)


def test_request_uses_labrole_cpu_cap_and_no_spot():
    r = request()
    assert r["RoleArn"] == "arn:aws:iam::123456789012:role/LabRole"
    assert r["ResourceConfig"]["InstanceType"] == "ml.m5.large"
    assert r["ResourceConfig"]["InstanceCount"] == 1
    assert 0 < r["StoppingCondition"]["MaxRuntimeInSeconds"] <= 3600
    assert r["EnableManagedSpotTraining"] is False
    assert "VpcConfig" not in r


def test_gpu_and_unlisted_instances_are_refused():
    for bad in ("ml.p3.2xlarge", "ml.g4dn.xlarge", "ml.m4.xlarge"):
        with pytest.raises(ValueError):
            request(instance_type=bad)
    assert request(instance_type="ml.c5.xlarge")["ResourceConfig"]["InstanceType"] == "ml.c5.xlarge"


def test_runtime_cap_cannot_exceed_one_hour():
    with pytest.raises(ValueError):
        request(max_runtime=7200)
    with pytest.raises(ValueError):
        request(max_runtime=0)


def test_channels_are_manifests_named_like_the_data_folders():
    r = request()
    channels = {c["ChannelName"]: c["DataSource"]["S3DataSource"] for c in r["InputDataConfig"]}
    assert set(channels) == {"features", "clean"}  # DATA_DIR/features/... and DATA_DIR/clean/...
    assert all(c["S3DataType"] == "ManifestFile" for c in channels.values())
    assert job.manifest("b", "clean") == [{"prefix": "s3://b/clean/"}, "unique_ingredients.parquet"]
    assert "linker_train.parquet" in job.manifest("b", "features")


def test_entry_point_is_a_json_encoded_hyperparameter_pointing_at_the_code():
    hp = request()["HyperParameters"]
    assert json.loads(hp["sagemaker_program"]) == "sagemaker_entry.py"
    assert json.loads(hp["sagemaker_submit_directory"]) == "s3://b/code/x.tar.gz"


def test_code_tarball_has_what_train_py_needs():
    with tarfile.open(fileobj=io.BytesIO(job.build_code_tarball()), mode="r:gz") as tar:
        names = set(tar.getnames())
    for needed in ("sagemaker_entry.py", "requirements.txt", "models/linker/train.py", "data/storage.py",
                   "data/commodity_rules.py", "data/taxonomy/commodities.yaml", "data/labels/linker_test.csv"):
        assert needed in names, needed
    assert not any(n.endswith((".parquet", ".joblib")) for n in names)  # no data or weights in the code tarball


def test_publish_model_unpacks_into_the_models_folder():
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        data = b"model"
        info = tarfile.TarInfo("linker/classifier.joblib")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))

    class FakeS3:
        puts = {}

        def get_object(self, Bucket, Key):
            assert Key == "models/linker-jobs/j/output/model.tar.gz"
            return {"Body": io.BytesIO(buffer.getvalue())}

        def put_object(self, Bucket, Key, Body):
            self.puts[Key] = Body

    s3 = FakeS3()
    published = job.publish_model(s3, "b", {"ModelArtifacts": {"S3ModelArtifacts": "s3://b/models/linker-jobs/j/output/model.tar.gz"}})
    assert published == ["s3://b/models/linker/classifier.joblib"]
    assert s3.puts == {"models/linker/classifier.joblib": b"model"}


def test_entry_point_end_to_end_with_a_fake_encoder(tmp_path):
    """Extract the tarball and run sagemaker_entry.py as the job would (inputs and model in temp folders).

    A fake `sentence_transformers` replaces the MiniLM download. This is what caught train.py writing
    docs/RESULTS.md before saving the model (the file must be in the tarball)."""
    import os
    import subprocess
    import sys

    import duckdb
    import pandas as pd

    code, inputs, model, fake = (tmp_path / n for n in ("code", "input", "model", "fake"))
    (inputs / "features").mkdir(parents=True)
    (inputs / "clean").mkdir()
    model.mkdir()
    (fake / "sentence_transformers").mkdir(parents=True)
    (fake / "sentence_transformers" / "__init__.py").write_text(
        "import hashlib\nimport numpy as np\n\n"
        "class SentenceTransformer:\n"
        "    def __init__(self, *a, **k): pass\n"
        "    def encode(self, texts, **k):\n"
        "        out = np.array([[b / 255 for b in hashlib.md5(t.encode()).digest()] for t in texts])\n"
        "        return out / np.linalg.norm(out, axis=1, keepdims=True)\n")
    with tarfile.open(fileobj=io.BytesIO(job.build_code_tarball()), mode="r:gz") as tar:
        tar.extractall(code)

    sheet = pd.read_csv(code / "data" / "labels" / "linker_test.csv").dropna(subset=["commodity"])
    labelled = sheet.assign(commodity=sheet.commodity.astype(str).str.strip())
    def write_parquet(df, path):  # DuckDB, not DataFrame.to_parquet(): pyarrow is not in our requirements
        con = duckdb.connect()
        con.register("frame", df)
        con.sql(f"COPY frame TO '{path.as_posix()}' (FORMAT PARQUET)")

    write_parquet(labelled[["text", "commodity"]], inputs / "features" / "linker_train.parquet")
    write_parquet(labelled[["text", "commodity"]], inputs / "features" / "linker_test_llm.parquet")
    write_parquet(pd.DataFrame({"text": labelled.text, "top_ingredient_id": ""}),
                  inputs / "clean" / "unique_ingredients.parquet")
    env = {**os.environ, "SM_INPUT_DATA_DIR": str(inputs), "SM_MODEL_DIR": str(model),
           "PYTHONPATH": str(fake), "MLFLOW_TRACKING_URI": f"file:{tmp_path / 'mlruns'}"}
    run = subprocess.run([sys.executable, str(code / "sagemaker_entry.py")], cwd=code, env=env,
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stdout[-1500:] + run.stderr[-1500:]
    assert (model / "linker" / "classifier.joblib").exists()
    assert (model / "linker" / "RESULTS.md").exists()


def test_missing_inputs_names_each_absent_key():
    class FakeS3:
        def head_object(self, Bucket, Key):
            if Key != "features/linker_train.parquet":
                raise KeyError(Key)

    assert job.missing_inputs(FakeS3(), "b") == ["s3://b/features/linker_test_llm.parquet",
                                                  "s3://b/clean/unique_ingredients.parquet"]


def test_estimated_cost_uses_billable_seconds():
    assert job.estimated_cost("ml.m5.large", 3600) == "~$0.115 (ml.m5.large at $0.115/h)"
    assert job.estimated_cost("ml.x", 10) == "n/a"
