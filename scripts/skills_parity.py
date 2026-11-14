"""Skills parity harness (S6): run the same prompts through Synchro and record
what happened, so results can be compared against OpenCode/another harness.

The harness drives Synchro's chat-stream API with a fixed prompt + preset/role,
streams the SSE events (assistant text, tool runs), and writes a JSON report:
    prompt -> { role, tool_calls: [skill_key,...], answer }

Usage:
    python scripts/skills_parity.py --base-url http://127.0.0.1:8000/api/v1 \
        --email you@example.com --password '...' \
        --preset personal_assistant --agent documentalist \
        --prompts-file _scratch/prompts.json --out _scratch/parity.json

`--prompts-file` is a JSON list of strings (or {"prompt": "...", "skill_keys": [...]}).

How to compare with OpenCode:
    opencode run --prompt '<same prompt>' --model <model> > out.md
and diff the `tool_calls` list and answer style/quality qualitatively. The point
is a stable, reproducible input set + a record of which skills were triggered.

This is a team/dev tool (not shipped to clients): needs a live backend + auth.
"""

from __future__ import annotations

import argparse
import json
import uuid

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchro skills parity harness (S6)")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--email", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--preset", default="personal_assistant")
    parser.add_argument("--agent", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--prompts-file", required=True, help="JSON list of prompts")
    parser.add_argument("--out", required=True, help="output JSON report path")
    args = parser.parse_args()

    with open(args.prompts_file, encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, list):
        print("prompts file must be a JSON list", file=sys.stderr)
        return 2
    prompts: list[tuple[str, list[str]]] = []
    for item in raw:
        if isinstance(item, str):
            prompts.append((item, []))
        elif isinstance(item, dict) and isinstance(item.get("prompt"), str):
            prompts.append((item["prompt"], list(item.get("skill_keys") or [])))
        else:
            print(f"skipping invalid prompt entry: {item!r}", file=sys.stderr)

    base = args.base_url.rstrip("/")
    report: dict = {"generated_at": None, "preset": args.preset,
                    "agent": args.agent, "model": args.model,
                    "entries": []}
    import datetime

    report["generated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

    with httpx.Client(timeout=120.0) as client:
        auth = client.post(
            f"{base}/auth/login", json={"email": args.email, "password": args.password}
        )
        auth.raise_for_status()
        tokens = auth.json()["tokens"]
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}

        model = args.model
        if model is None:
            model = client.get(f"{base}/models", headers=headers).json()["default_model"]

        for prompt, want in prompts:
            conv = client.post(
                f"{base}/conversations",
                json={
                    "model": model,
                    "preset_key": args.preset,
                    "agent_key": args.agent,
                },
                headers=headers,
            )
            conv.raise_for_status()
            conversation_id = conv.json()["id"]

            tool_calls: list[str] = []
            answer_parts: list[str] = []
            with client.stream(
                "POST",
                f"{base}/conversations/{conversation_id}/messages/stream",
                json={"content": prompt},
                headers=headers,
            ) as response:
                response.raise_for_status()
                event_name = ""
                for line in response.iter_lines():
                    if not line:
                        continue
                    if line.startswith("event:"):
                        event_name = line.removeprefix("event:").strip()
                    elif line.startswith("data:"):
                        piece = line.removeprefix("data:").strip()
                        if not piece:
                            continue
                        data = json.loads(piece)
                        if event_name == "tool_confirmation" or (
                            data.get("type") == "tool_run"
                        ):
                            tool_calls.append(data.get("skill_key") or data.get("name") or "")
                        elif event_name in ("text", "message") or (
                            isinstance(data.get("content"), str)
                        ):
                            answer_parts.append(data.get("content") or "")

            report["entries"].append(
                {
                    "prompt": prompt,
                    "requested_skill_keys": want,
                    "tool_calls": tool_calls,
                    "answer": "".join(answer_parts).strip(),
                }
            )
            print(f"[{len(report['entries'])}/{len(prompts)}] tool_calls={tool_calls}")

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())