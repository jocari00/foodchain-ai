"""Small load test of the deployed API and website (Lambda function URLs), for the cloud report.

    python infra/load_test.py <ApiUrl> [<WebUrl>] [--requests 40] [--parallel 4]

1. Cold start: the first request to each endpoint after idle (run it when the functions have been idle ~15 min).
2. Warm load: `--requests` requests per endpoint, `--parallel` at a time.
Prints a Markdown table (paste it into docs/CLOUD_REPORT.md → "Evidence").

Learner Lab: Lambda allows 10 concurrent executions for the whole account, and each website request also calls
the API, so `--parallel` is capped at 4 (up to 8 executions). The agent (/agent/chat) is not tested: it calls the
external LLM, whose free tier has rate limits. Standard library only.
"""

import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

MAX_PARALLEL = 4


def endpoints(api: str, web: str | None) -> list[tuple[str, str, bytes | None]]:
    """(name, url, JSON body for POST or None for GET)."""
    scenario = json.dumps({"commodity": "cocoa", "shock_pct": 40, "limit": 10}).encode()
    found = [
        ("API GET /health", f"{api}/health", None),
        ("API GET /products/search?q=chocolate", f"{api}/products/search?q=chocolate&limit=10", None),
        ("API POST /scenario (cocoa +40%)", f"{api}/scenario", scenario),
    ]
    if web:
        found += [("Web GET / (home)", f"{web}/", None),
                  ("Web GET /scenario (cocoa +40%)", f"{web}/scenario?commodity=cocoa&shock=40", None)]
    return found


def call(url: str, body: bytes | None, timeout_s: float = 120) -> tuple[float, int]:
    """(seconds, HTTP status; 0 = no response)."""
    request = urllib.request.Request(url, data=body, method="POST" if body else "GET",
                                     headers={"Content-Type": "application/json"} if body else {})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        status = error.code
    except (urllib.error.URLError, TimeoutError):
        status = 0
    return time.perf_counter() - start, status


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(p / 100 * (len(ordered) - 1)))]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("api_url")
    parser.add_argument("web_url", nargs="?")
    parser.add_argument("--requests", type=int, default=40, help="warm requests per endpoint (default 40)")
    parser.add_argument("--parallel", type=int, default=MAX_PARALLEL, help=f"at a time (max {MAX_PARALLEL})")
    args = parser.parse_args()
    parallel = max(1, min(args.parallel, MAX_PARALLEL))
    api, web = args.api_url.rstrip("/"), args.web_url.rstrip("/") if args.web_url else None

    rows = []
    for name, url, body in endpoints(api, web):
        first_s, first_status = call(url, body)
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            results = list(pool.map(lambda _: call(url, body), range(args.requests)))
        ok = [s for s, status in results if 200 <= status < 300]
        errors = len(results) - len(ok)
        rows.append((name, first_s, first_status, ok, errors))
        print(f"{name}: first {first_s:.2f} s (HTTP {first_status}), "
              f"{len(ok)}/{len(results)} OK", flush=True)

    print(f"\n{args.requests} warm requests per endpoint, {parallel} in parallel "
          f"({time.strftime('%Y-%m-%d %H:%M')}):\n")
    print("| Endpoint | First request (s) | Warm p50 (s) | Warm p90 (s) | Warm max (s) | Errors |")
    print("|---|---|---|---|---|---|")
    for name, first_s, first_status, ok, errors in rows:
        first = f"{first_s:.2f}" + ("" if 200 <= first_status < 300 else f" (HTTP {first_status})")
        warm = [f"{statistics.median(ok):.2f}", f"{percentile(ok, 90):.2f}", f"{max(ok):.2f}"] if ok else ["—"] * 3
        print(f"| {name} | {first} | {' | '.join(warm)} | {errors} |")


if __name__ == "__main__":
    main()
