"""Launch the C1 linker training (models/linker/train.py) as a SageMaker training job in the Learner Lab.

    python models/linker/sagemaker_job.py --bucket <data-lake-bucket>            # run, wait, publish the model
    python models/linker/sagemaker_job.py --bucket <bucket> --dry-run            # print the request, call nothing

What it does:
  1. packs sagemaker_entry.py + models/linker + data/*.py + data/taxonomy + the test labels + requirements into
     s3://<bucket>/code/linker-<ts>.tar.gz;
  2. writes one manifest per input channel (the few Parquet files train.py reads from features/ and clean/);
  3. create_training_job: AWS-managed PyTorch CPU image, LabRole, ml.m5.large, runtime cap, no spot, no GPU, no VPC;
  4. waits, prints status, duration and billable seconds (for the cost report);
  5. unpacks the model into s3://<bucket>/models/linker/classifier.joblib, where the API reads MODELS_DIR=s3://<bucket>/models.

Learner Lab rules (docs/PLAN.md): LabRole only (no IAM), ml.t3 / m5 / c5 only, training jobs only (no endpoints,
no notebooks). Needs fresh lab credentials in the environment and the data uploaded with infra/upload_data.sh.
"""

import argparse
import io
import json
import tarfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REGION = "us-east-1"
ROLE_NAME = "LabRole"
# AWS-managed Deep Learning Container (PyTorch, CPU). Override with --image if the lab cannot pull it.
IMAGE = "763104351884.dkr.ecr.us-east-1.amazonaws.com/pytorch-training:2.1.0-cpu-py310"
INSTANCE_TYPE = "ml.m5.large"
ALLOWED_INSTANCE_PREFIXES = ("ml.t3.", "ml.m5.", "ml.c5.")  # Learner Lab: no GPU instances
MAX_RUNTIME_SECONDS = 3600
INPUT_FILES = {  # channel -> files train.py reads under DATA_DIR/<channel>/
    "features": ["linker_train.parquet", "linker_test_llm.parquet"],
    "clean": ["unique_ingredients.parquet"],
}
CODE_FILES = [  # (source in the repo, path inside the tarball)
    ("models/linker/sagemaker_entry.py", "sagemaker_entry.py"),
    ("models/linker/requirements-sagemaker.txt", "requirements.txt"),
    ("models/__init__.py", "models/__init__.py"),
    ("models/linker/__init__.py", "models/linker/__init__.py"),
    ("models/linker/train.py", "models/linker/train.py"),
    ("data/labels/linker_test.csv", "data/labels/linker_test.csv"),
    # train.py updates the C1 row of docs/RESULTS.md BEFORE it saves the model: without the file the job would crash
    ("docs/RESULTS.md", "docs/RESULTS.md"),
]
PRICE_PER_HOUR = {"ml.m5.large": 0.115, "ml.m5.xlarge": 0.230, "ml.c5.xlarge": 0.204}  # us-east-1, on demand


def role_arn(account_id: str) -> str:
    return f"arn:aws:iam::{account_id}:role/{ROLE_NAME}"


def code_members() -> list[tuple[Path, str]]:
    """Every file that goes into the code tarball, as (source path, name inside the tarball)."""
    members = [(ROOT / src, dest) for src, dest in CODE_FILES if (ROOT / src).exists()]
    members += [(p, f"data/{p.name}") for p in sorted((ROOT / "data").glob("*.py"))]
    members += [(p, f"data/taxonomy/{p.name}") for p in sorted((ROOT / "data" / "taxonomy").glob("*.yaml"))]
    return members


def build_code_tarball() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for source, name in code_members():
            tar.add(source, arcname=name)
    return buffer.getvalue()


def manifest(bucket: str, channel: str) -> list:
    """SageMaker ManifestFile: a prefix, then the file names under it (only these are downloaded)."""
    return [{"prefix": f"s3://{bucket}/{channel}/"}, *INPUT_FILES[channel]]


def build_request(bucket: str, account_id: str, job_name: str, code_uri: str, manifest_uris: dict,
                  instance_type: str = INSTANCE_TYPE, max_runtime: int = MAX_RUNTIME_SECONDS,
                  image: str = IMAGE) -> dict:
    """The create_training_job request. Pure function: tests check the Learner Lab rules without AWS."""
    if not instance_type.startswith(ALLOWED_INSTANCE_PREFIXES):
        raise ValueError(f"{instance_type}: Learner Lab allows only ml.t3 / ml.m5 / ml.c5 (CPU)")
    if not 0 < max_runtime <= MAX_RUNTIME_SECONDS:
        raise ValueError(f"max_runtime must be between 1 and {MAX_RUNTIME_SECONDS} seconds")
    return {
        "TrainingJobName": job_name,
        "RoleArn": role_arn(account_id),
        "AlgorithmSpecification": {"TrainingImage": image, "TrainingInputMode": "File"},
        # The framework container runs sagemaker_program from the tarball and pip-installs its requirements.txt.
        # Hyperparameter values are JSON-encoded strings, as the SageMaker SDK sends them.
        "HyperParameters": {
            "sagemaker_program": json.dumps("sagemaker_entry.py"),
            "sagemaker_submit_directory": json.dumps(code_uri),
            "sagemaker_region": json.dumps(REGION),
            "sagemaker_job_name": json.dumps(job_name),
        },
        "InputDataConfig": [
            {"ChannelName": channel,
             "DataSource": {"S3DataSource": {"S3DataType": "ManifestFile", "S3Uri": uri,
                                             "S3DataDistributionType": "FullyReplicated"}}}
            for channel, uri in manifest_uris.items()
        ],
        "OutputDataConfig": {"S3OutputPath": f"s3://{bucket}/models/linker-jobs/"},
        "ResourceConfig": {"InstanceType": instance_type, "InstanceCount": 1, "VolumeSizeInGB": 10},
        "StoppingCondition": {"MaxRuntimeInSeconds": max_runtime},
        "EnableManagedSpotTraining": False,
        "EnableNetworkIsolation": False,  # the job downloads the MiniLM encoder from Hugging Face
    }


def missing_inputs(s3, bucket: str) -> list[str]:
    """S3 keys the job reads that are not in the bucket (checked before starting, so it fails with a clear message)."""
    missing = []
    for channel, files in INPUT_FILES.items():
        for name in files:
            try:
                s3.head_object(Bucket=bucket, Key=f"{channel}/{name}")
            except Exception:  # botocore ClientError 404/403: either way the job could not read it
                missing.append(f"s3://{bucket}/{channel}/{name}")
    return missing


def estimated_cost(instance_type: str, billable_seconds) -> str:
    price = PRICE_PER_HOUR.get(instance_type)
    if price is None or billable_seconds is None:
        return "n/a"
    return f"~${price * billable_seconds / 3600:.3f} ({instance_type} at ${price}/h)"


def upload_inputs(s3, bucket: str, stamp: str) -> tuple[str, dict]:
    """Upload the code tarball and one manifest per channel; return the code URI and the manifest URIs."""
    code_key = f"code/linker-{stamp}.tar.gz"
    s3.put_object(Bucket=bucket, Key=code_key, Body=build_code_tarball())
    manifests = {}
    for channel in INPUT_FILES:
        key = f"code/linker-{stamp}-{channel}.manifest"
        s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(manifest(bucket, channel)).encode())
        manifests[channel] = f"s3://{bucket}/{key}"
    return f"s3://{bucket}/{code_key}", manifests


def wait(sm, job_name: str, poll_seconds: int = 30) -> dict:
    while True:
        job = sm.describe_training_job(TrainingJobName=job_name)
        status = job["TrainingJobStatus"]
        print(f"{time.strftime('%H:%M:%S')} {status} ({job.get('SecondaryStatus', '')})")
        if status in ("Completed", "Failed", "Stopped"):
            return job
        time.sleep(poll_seconds)


def publish_model(s3, bucket: str, job: dict) -> list[str]:
    """Unpack the job's model.tar.gz into s3://<bucket>/models/ so the API finds models/linker/classifier.joblib."""
    out = job["ModelArtifacts"]["S3ModelArtifacts"]  # s3://bucket/key
    key = out.removeprefix(f"s3://{bucket}/")
    body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    published = []
    with tarfile.open(fileobj=io.BytesIO(body), mode="r:gz") as tar:
        for member in tar.getmembers():
            if member.isfile():
                s3.put_object(Bucket=bucket, Key=f"models/{member.name}", Body=tar.extractfile(member).read())
                published.append(f"s3://{bucket}/models/{member.name}")
    return published


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bucket", required=True, help="data lake bucket (the FoodChainData stack output)")
    parser.add_argument("--instance-type", default=INSTANCE_TYPE)
    parser.add_argument("--max-runtime", type=int, default=MAX_RUNTIME_SECONDS, help="seconds, at most 3600")
    parser.add_argument("--image", default=IMAGE)
    parser.add_argument("--no-wait", action="store_true", help="start the job and return")
    parser.add_argument("--dry-run", action="store_true", help="print the request; no AWS calls")
    args = parser.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    job_name = f"foodchain-linker-{stamp}"
    if args.dry_run:
        uris = {c: f"s3://{args.bucket}/code/linker-{stamp}-{c}.manifest" for c in INPUT_FILES}
        request = build_request(args.bucket, "123456789012", job_name, f"s3://{args.bucket}/code/linker-{stamp}.tar.gz",
                                uris, args.instance_type, args.max_runtime, args.image)
        print(json.dumps(request, indent=2))
        return

    import boto3

    account = boto3.client("sts", region_name=REGION).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=REGION)
    sm = boto3.client("sagemaker", region_name=REGION)
    absent = missing_inputs(s3, args.bucket)
    if absent:
        raise SystemExit("Missing training inputs (upload them, or regenerate with models/linker/llm_label.py):\n  "
                         + "\n  ".join(absent))
    code_uri, manifests = upload_inputs(s3, args.bucket, stamp)
    request = build_request(args.bucket, account, job_name, code_uri, manifests,
                            args.instance_type, args.max_runtime, args.image)
    sm.create_training_job(**request)
    print(f"Started {job_name} on {args.instance_type} (cap {args.max_runtime} s)")
    if args.no_wait:
        return
    job = wait(sm, job_name)
    print(f"\nStatus: {job['TrainingJobStatus']}")
    print(f"Training time: {job.get('TrainingTimeInSeconds')} s, billable: {job.get('BillableTimeInSeconds')} s")
    print(f"Estimated cost: {estimated_cost(args.instance_type, job.get('BillableTimeInSeconds'))}")
    if job["TrainingJobStatus"] != "Completed":
        raise SystemExit(f"Job did not complete: {job.get('FailureReason', 'see CloudWatch /aws/sagemaker/TrainingJobs')}")
    for uri in publish_model(s3, args.bucket, job):
        print("Published", uri)


if __name__ == "__main__":
    main()
