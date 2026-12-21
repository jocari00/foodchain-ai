"""Smoke test: the demo path with one product, against a running API.

    python scripts/smoke_test.py https://<ApiUrl>        # the API URL that infra/deploy.sh prints
    python scripts/smoke_test.py http://localhost:8000   # a local API (uvicorn api.main:app)

Steps: health -> search "nutella" -> the product's commodity exposure for cocoa +40% -> the "cocoa +40%"
scenario -> less-exposed substitutes. Only the standard library, so it runs without installing anything.
Prints one line per step and exits 1 at the first failure. The first call can take 10-17 s on a cold Lambda.
"""

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

NUTELLA = "3017620420047"  # used if the search does not return it first


def call(base: str, path: str, body: dict | None = None) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(base + path, data=data, method="POST" if body is not None else "GET",
                                     headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())


def step(name: str, fn):
    start = time.time()
    try:
        detail = fn()
    except (urllib.error.URLError, KeyError, IndexError, ValueError, AssertionError) as e:
        print(f"FAIL  {name}: {type(e).__name__}: {e}")
        sys.exit(1)
    print(f"ok    {name} ({time.time() - start:.1f} s): {detail}")


def main(base: str) -> None:
    base = base.rstrip("/")
    found = {}

    def health():
        assert call(base, "/health")["status"] == "ok"
        return "API is up"

    def search():
        results = call(base, "/products/search?q=" + urllib.parse.quote("nutella") + "&limit=5")["results"]
        assert results, "no products found for 'nutella'"
        codes = [r["code"] for r in results]
        found["code"] = NUTELLA if NUTELLA in codes else codes[0]
        return f"{len(results)} results, using {found['code']}"

    def exposure():
        result = call(base, f"/products/{found['code']}/exposure?shock_pct=40")
        rows = {c["commodity"]: c for c in result["commodities"]}
        assert "cocoa" in rows, "product has no cocoa exposure"
        cocoa = rows["cocoa"]
        return (f"cocoa {cocoa['exposure_pct']}% of the product, estimated shelf price "
                f"{cocoa['estimated_price_change_pct']}% for cocoa +40%; other commodities: "
                + ", ".join(f"{k} {v['exposure_pct']}%" for k, v in rows.items() if k != "cocoa"))

    def scenario():
        result = call(base, "/scenario", {"commodity": "cocoa", "shock_pct": 40, "horizon_months": 12, "limit": 5})
        category = result["category"]
        assert result["exposed_products"] > 0, "no exposed products"
        return (f"{result['exposed_products']} exposed products, category impact {category['impact_pct']}% "
                f"after 12 months (model reliable: {category['price_model_reliable']})")

    def substitutes():
        result = call(base, f"/products/{found['code']}/substitutes?commodity=cocoa&limit=5")
        return f"{len(result['substitutes'])} less-exposed alternatives"

    step("health", health)
    step("search", search)
    step("exposure", exposure)
    step("scenario", scenario)
    step("substitutes", substitutes)
    print("Smoke test passed.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
