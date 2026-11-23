"""deploy.sh and status.sh against fake aws / docker / npx / curl commands (no AWS account, nothing is deployed).

Each fake command logs its arguments, so the tests check the order of the calls and what is skipped."""

import shutil
import subprocess
from pathlib import Path

import pytest

INFRA = Path(__file__).resolve().parents[1]

FAKE_AWS = r"""#!/usr/bin/env bash
echo "aws $*" >> "$LOG"
case "$*" in
  "sts get-caller-identity"*) [ -n "${FAIL_STS:-}" ] && exit 255; echo 123456789012 ;;
  *"OutputKey=='WebUrl'"*) echo "https://web.example/" ;;
  *"OutputKey=='ApiUrl'"*) echo "https://api.example/" ;;
  *"OutputKey=='BucketName'"*) echo "foodchain-bucket" ;;
  *"OutputKey=='StateMachineArn'"*) echo "arn:aws:states:us-east-1:123456789012:stateMachine:foodchain-price-refresh" ;;
  *"OutputKey=="*) echo "None" ;;
  *"StackStatus"*) echo "UPDATE_COMPLETE" ;;
  *"describe-stack-resources --stack-name FoodChainApp"*) echo "FoodChainApp-Api1" ;;
  *"describe-stack-resources"*) ;;
  "lambda get-function --function-name"*) printf 'Inactive\tIdle\tSuccessful\t123456789012.dkr.ecr.us-east-1.amazonaws.com/foodchain-api:abc123\n' ;;
  "lambda get-function-url-config"*) echo "https://api.example/" ;;
  "ecr describe-images"*) exit 254 ;;        # the image is gone
  "ecr get-login-password"*) echo token ;;
esac
exit 0
"""
LOGGING_FAKE = '#!/usr/bin/env bash\necho "$(basename "$0") $*" >> "$LOG"\n'
FAKE_CURL = LOGGING_FAKE + 'echo "${HTTP_CODE:-200}"\n'
# `docker login --password-stdin` reads the password from a pipe (aws ecr get-login-password | docker login). A fake that
# exits without reading it lets the writer hit a closed pipe now and then: SIGPIPE, exit 141, a flaky CI failure.
FAKE_DOCKER = LOGGING_FAKE + 'case "$*" in *--password-stdin*) cat >/dev/null ;; esac\n'


@pytest.fixture()
def repo(tmp_path):
    """A throwaway copy of the repo layout the scripts need, with fake commands first on the PATH."""
    root = tmp_path / "repo"
    (root / "infra" / "cdk.out").mkdir(parents=True)
    for script in ("deploy.sh", "status.sh", "upload_data.sh", "push_images.sh"):
        shutil.copy(INFRA / script, root / "infra" / script)
    for stack in ("FoodChainData", "FoodChainApp", "FoodChainPipeline"):   # no FoodChainRefresh template
        (root / "infra" / "cdk.out" / f"{stack}.template.json").write_text("{}")
    subprocess.run("git init -q && git -c user.email=t@t -c user.name=t commit -q --allow-empty -m x",
                   shell=True, cwd=root, check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {"aws": FAKE_AWS, "docker": FAKE_DOCKER, "npx": LOGGING_FAKE, "curl": FAKE_CURL,
                       "sleep": LOGGING_FAKE}.items():
        (bin_dir / name).write_text(body)
        (bin_dir / name).chmod(0o755)
    return root, bin_dir, tmp_path / "calls.log"


def run(repo, script: str, *args: str, **env: str):
    root, bin_dir, log = repo
    environment = {"PATH": f"{bin_dir}:/usr/bin:/bin", "LOG": str(log), "HOME": str(root),
                   "SKIP_SECRET": "1", **env}
    result = subprocess.run(["bash", f"infra/{script}", *args], cwd=root, env=environment,
                            capture_output=True, text=True)
    calls = log.read_text().splitlines() if log.exists() else []
    return result, calls


def index(calls: list[str], fragment: str) -> int:
    return next(i for i, call in enumerate(calls) if fragment in call)


def test_deploy_runs_every_step_in_order(repo):
    result, calls = run(repo, "deploy.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    order = [index(calls, "sts get-caller-identity"), index(calls, "npx -y aws-cdk@2 synth"),
             index(calls, "--stack-name FoodChainData --template-file"), index(calls, "s3 sync"),
             index(calls, "docker push"), index(calls, "--stack-name FoodChainApp --template-file"),
             index(calls, "--stack-name FoodChainPipeline --template-file")]
    assert order == sorted(order)
    tag = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo[0], capture_output=True,
                         text=True).stdout.strip()
    assert any(f"image_tag={tag}" in c for c in calls)
    assert not any("FoodChainRefresh --template-file" in c for c in calls)   # no template: skipped
    assert "FoodChainRefresh: not in this version, skipped" in result.stdout
    assert "Website: https://web.example/" in result.stdout
    assert "stepfunctions start-execution" in result.stdout


def test_deploy_with_tag_reuses_images_and_passes_alert_email(repo):
    result, calls = run(repo, "deploy.sh", "--tag", "abc123", ALERT_EMAIL="team@example.com", SKIP_DATA="1")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any(c.startswith("docker") for c in calls)
    assert not any("s3 sync" in c for c in calls)
    assert any("image_tag=abc123" in c and "alert_email=team@example.com" in c for c in calls)


def test_deploy_stops_without_credentials(repo):
    result, calls = run(repo, "deploy.sh", FAIL_STS="1")
    assert result.returncode == 1
    assert "No valid AWS credentials" in result.stdout
    assert not any("cloudformation deploy" in c for c in calls)


def test_deploy_reports_when_the_api_does_not_answer(repo):
    result, _ = run(repo, "deploy.sh", "--tag", "abc123", SKIP_DATA="1", HTTP_CODE="502")
    assert result.returncode == 2
    assert "bash infra/status.sh" in result.stdout


def test_status_explains_an_inactive_function_with_a_missing_image(repo):
    result, calls = run(repo, "status.sh")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "FoodChainApp: UPDATE_COMPLETE" in result.stdout
    assert "state: Inactive" in result.stdout and "→ Inactive" in result.stdout
    assert "foodchain-api:abc123 MISSING from ECR" in result.stdout
    assert "https://api.example/health" in "\n".join(calls)
    assert not any(" deploy " in f" {c} " or "put-" in c or "delete" in c for c in calls)  # read-only
