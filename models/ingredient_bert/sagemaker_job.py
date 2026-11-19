"""Launch the Ingredient BERT (C7) training as a SageMaker training job in the Learner Lab.

    python models/ingredient_bert/sagemaker_job.py --bucket <data-lake-bucket> [--epochs 3 --max-minutes 40]
    python models/ingredient_bert/sagemaker_job.py --bucket <bucket> --dry-run     # print the request, call nothing

Same pattern as models/linker/sagemaker_job.py (whose helpers it reuses): code tarball + one manifest channel
(clean/ingredients.parquet), AWS PyTorch CPU image, LabRole, ml.m5.xlarge, runtime cap, no spot, no GPU, no VPC.
The model ends up in s3://<bucket>/models/ingredient_bert/. Learner Lab rules: ml.t3 / m5 / c5 only, no endpoints.
"""

import argparse
import io
import json
import sys
import tarfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # python models/ingredient_bert/sagemaker_job.py`n
from models.linker import sagemaker_job as base  # noqa: E402

ROOT = base.ROOT
INSTANCE_TYPE = "ml.m5.xlarge"
INPUT_FILES = {"clean": ["ingredients.parquet"]}
CODE_FILES = [
    ("models/ingredient_bert/sagemaker_entry.py", "sagemaker_entry.py"),
    ("models/ingredient_bert/requirements-sagemaker.txt", "requirements.txt"),
    ("models/__init__.py", "models/__init__.py"),
    ("docs/RESULTS.md", "docs/RESULTS.md"),  # train.py updates the C7 row of this file
]
CODE_DIRS = ["models/ingredient_bert"]  # every .py file of these folders (not the tests)


def code_members() -> list[tuple[Path, str]]:
    members = [(ROOT / src, dest) for src, dest in CODE_FILES if (ROOT / src).exists()]
    for folder in CODE_DIRS:
        members += [(p, f"{folder}/{p.name}") for p in sorted((ROOT / folder).glob("*.py"))
                    if p.name not in ("sagemaker_entry.py", "sagemaker_job.py")]
    members += [(p, f"data/{p.name}") for p in sorted((ROOT / "data").glob("*.py"))]
    return members


def build_code_tarball() -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        for source, name in code_members():
            tar.add(source, arcname=name)
    return buffer.getvalue()


def manifest(bucket: str, channel: str) -> list:
    return [{"prefix": f"s3://{bucket}/{channel}/"}, *INPUT_FILES[channel]]


def build_request(bucket: str, account_id: str, job_name: str, code_uri: str, manifest_uris: dict,
                  instance_type: str = INSTANCE_TYPE, max_runtime: int = base.MAX_RUNTIME_SECONDS,
                  image: str = base.IMAGE, epochs: int = 3, max_minutes: int = 40) -> dict:
    """create_training_job request. Pure function: tests check the Learner Lab rules without AWS."""
    if not instance_type.startswith(base.ALLOWED_INSTANCE_PREFIXES):
        raise ValueError(f"{instance_type}: Learner Lab allows only ml.t3 / ml.m5 / ml.c5 (CPU)")
    if not 0 < max_runtime <= base.MAX_RUNTIME_SECONDS:
        raise ValueError(f"max_runtime must be between 1 and {base.MAX_RUNTIME_SECONDS} seconds")
    if max_minutes * 60 >= max_runtime:
        raise ValueError("--max-minutes must leave time to evaluate and save before the runtime cap")
    return {
        "TrainingJobName": job_name,
        "RoleArn": base.role_arn(account_id),
        "AlgorithmSpecification": {"TrainingImage": image, "TrainingInputMode": "File"},
        "HyperParameters": {
            "sagemaker_program": json.dumps("sagemaker_entry.py"),
            "sagemaker_submit_directory": json.dumps(code_uri),
            "sagemaker_region": json.dumps(base.REGION),
            "sagemaker_job_name": json.dumps(job_name),
            "epochs": json.dumps(epochs),  # passed to train.py as --epochs 3 --max-minutes 40
            "max-minutes": json.dumps(max_minutes),
        },
        "InputDataConfig": [
            {"ChannelName": channel,
             "DataSource": {"S3DataSource": {"S3DataType": "ManifestFile", "S3Uri": uri,
                                             "S3DataDistributionType": "FullyReplicated"}}}
            for channel, uri in manifest_uris.items()
        ],
        "OutputDataConfig": {"S3OutputPath": f"s3://{bucket}/models/ingredient-bert-jobs/"},
        "ResourceConfig": {"InstanceType": instance_type, "InstanceCount": 1, "VolumeSizeInGB": 20},
        "StoppingCondition": {"MaxRuntimeInSeconds": max_runtime},
        "EnableManagedSpotTraining": False,
        "EnableNetworkIsolation": False,
    }


def missing_inputs(s3, bucket: str) -> list[str]:
    missing = []
    for channel, files in INPUT_FILES.items():
        for name in files:
            try:
                s3.head_object(Bucket=bucket, Key=f"{channel}/{name}")
            except Exception:
                missing.append(f"s3://{bucket}/{channel}/{name}")
    return missing


def upload_inputs(s3, bucket: str, stamp: str) -> tuple[str, dict]:
    code_key = f"code/ingredient-bert-{stamp}.tar.gz"
    s3.put_object(Bucket=bucket, Key=code_key, Body=build_code_tarball())
    manifests = {}
    for channel in INPUT_FILES:
        key = f"code/ingredient-bert-{stamp}-{channel}.manifest"
        s3.put_object(Bucket=bucket, Key=key, Body=json.dumps(manifest(bucket, channel)).encode())
        manifests[channel] = f"s3://{bucket}/{key}"
    return f"s3://{bucket}/{code_key}", manifests


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--bucket", required=True)
    parser.add_argument("--instance-type", default=INSTANCE_TYPE)
    parser.add_argument("--max-runtime", type=int, default=base.MAX_RUNTIME_SECONDS, help="seconds, at most 3600")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--max-minutes", type=int, default=40, help="training stops after this long")
    parser.add_argument("--image", default=base.IMAGE)
    parser.add_argument("--no-wait", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="print the request; no AWS calls")
    args = parser.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M%S")
    job_name = f"foodchain-ingredient-bert-{stamp}"
    options = dict(instance_type=args.instance_type, max_runtime=args.max_runtime, image=args.image,
                   epochs=args.epochs, max_minutes=args.max_minutes)
    if args.dry_run:
        uris = {c: f"s3://{args.bucket}/code/ingredient-bert-{stamp}-{c}.manifest" for c in INPUT_FILES}
        print(json.dumps(build_request(args.bucket, "123456789012", job_name,
                                       f"s3://{args.bucket}/code/ingredient-bert-{stamp}.tar.gz", uris, **options),
                         indent=2))
        return

    import boto3

    account = boto3.client("sts", region_name=base.REGION).get_caller_identity()["Account"]
    s3 = boto3.client("s3", region_name=base.REGION)
    sm = boto3.client("sagemaker", region_name=base.REGION)
    absent = missing_inputs(s3, args.bucket)
    if absent:
        raise SystemExit("Missing training inputs (upload with infra/upload_data.sh):\n  " + "\n  ".join(absent))
    code_uri, manifests = upload_inputs(s3, args.bucket, stamp)
    sm.create_training_job(**build_request(args.bucket, account, job_name, code_uri, manifests, **options))
    print(f"Started {job_name} on {args.instance_type} (cap {args.max_runtime} s, training stops at {args.max_minutes} min)")
    if args.no_wait:
        return
    job = base.wait(sm, job_name)
    print(f"\nStatus: {job['TrainingJobStatus']}")
    print(f"Training time: {job.get('TrainingTimeInSeconds')} s, billable: {job.get('BillableTimeInSeconds')} s")
    print(f"Estimated cost: {base.estimated_cost(args.instance_type, job.get('BillableTimeInSeconds'))}")
    if job["TrainingJobStatus"] != "Completed":
        raise SystemExit(f"Job did not complete: {job.get('FailureReason', 'see CloudWatch /aws/sagemaker/TrainingJobs')}")
    for uri in base.publish_model(s3, args.bucket, job):
        print("Published", uri)


if __name__ == "__main__":
    main()
