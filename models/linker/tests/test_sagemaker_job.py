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
