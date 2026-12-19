"""Manual parser-service load check for VPS sizing (stage 12b, H2).

Run by hand against the isolated parser service (for example from the backend
container on the internal network):

    docker compose exec -T backend python /app/parser_load_test.py \
        --url http://parser:8200 --endpoint extract --requests 6

It sends N parallel small /extract or /sheet requests and prints per-request
latency/status plus a short JSON summary. Not part of CI.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def _payload(endpoint: str) -> tuple[str, dict]:
    if endpoint == "sheet":
        data = "name,value\n" + "".join(f"row{i},{i}\n" for i in range(20))
        return (
            "/sheet",
            {
                "filename": "sample.csv",
                "data_base64": base64.b64encode(data.encode("utf-8")).decode("ascii"),
            },
        )
    data = ("Synchro parser load test line\n" * 40).encode("utf-8")
    return (
        "/extract",
        {
            "filename": "sample.txt",
            "data_base64": base64.b64encode(data).decode("ascii"),
            "max_chars": 20000,
        },
    )


def _request(url: str, path: str, payload: dict, timeout: float) -> dict:
    started = time.monotonic()
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        f"{url.rstrip('/')}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    status: int | None = None
    detail = ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw else {}
            detail = str(parsed.get("status") or ("ok" if status == 200 else ""))
    except urllib.error.HTTPError as exc:
        status = exc.code
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw) if raw else {}
            detail = str(parsed.get("detail") or parsed.get("status") or "")
        except ValueError:
            detail = raw[:200]
    except Exception as exc:  # noqa: BLE001 - manual diagnostic script
        detail = f"{type(exc).__name__}: {exc}"
    latency_ms = int(round((time.monotonic() - started) * 1000))
    return {"status": status, "latency_ms": latency_ms, "detail": detail}


def main() -> int:
    parser = argparse.ArgumentParser(description="Parser service manual load check")
    parser.add_argument(
        "--url",
        default=os.environ.get("SYNCHRO_PARSER_URL", "http://parser:8200"),
        help="Parser service base URL",
    )
    parser.add_argument(
        "--endpoint",
        choices=("extract", "sheet"),
        default="extract",
        help="Endpoint to exercise",
    )
    parser.add_argument("--requests", type=int, default=6, help="Number of parallel requests")
    parser.add_argument("--timeout", type=float, default=45.0, help="Request timeout, seconds")
    args = parser.parse_args()

    count = max(1, args.requests)
    path, payload = _payload(args.endpoint)
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=count) as pool:
        results = list(
            pool.map(lambda _i: _request(args.url, path, payload, args.timeout), range(count))
        )
    total_ms = int(round((time.monotonic() - started) * 1000))

    for index, result in enumerate(results, start=1):
        print(
            f"#{index} status={result['status']} latency_ms={result['latency_ms']} "
            f"detail={result['detail']}"
        )
    failures = [r for r in results if r["status"] != 200]
    latencies = sorted(r["latency_ms"] for r in results)
    summary = {
        "url": args.url,
        "endpoint": path,
        "requests": count,
        "ok": count - len(failures),
        "errors": len(failures),
        "statuses": sorted({str(r["status"]) for r in results}),
        "avg_latency_ms": int(round(sum(latencies) / len(latencies))),
        "max_latency_ms": latencies[-1],
        "total_ms": total_ms,
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
