from __future__ import annotations

import argparse
import json
import sys
import uuid

import httpx


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchro end-to-end smoke test")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/api/v1")
    parser.add_argument("--email", default=f"smoke-{uuid.uuid4().hex[:8]}@example.com")
    parser.add_argument("--password", default="smoke-password-123")
    parser.add_argument("--register", action="store_true")
    args = parser.parse_args()

    base = args.base_url.rstrip("/")
    with httpx.Client(timeout=60.0) as client:
        if args.register:
            auth = client.post(
                f"{base}/auth/register",
                json={"email": args.email, "password": args.password},
            )
        else:
            auth = client.post(
                f"{base}/auth/login",
                json={"email": args.email, "password": args.password},
            )
        auth.raise_for_status()
        tokens = auth.json()["tokens"]
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}

        models = client.get(f"{base}/models", headers=headers)
        models.raise_for_status()
        model = models.json()["default_model"]
        print(f"auth ok, model={model}")

        conversation = client.post(
            f"{base}/conversations", json={"model": model}, headers=headers
        )
        conversation.raise_for_status()
        conversation_id = conversation.json()["id"]

        events: list[tuple[str, dict]] = []
        with client.stream(
            "POST",
            f"{base}/conversations/{conversation_id}/messages/stream",
            json={"content": "Smoke test: reply with one short sentence."},
            headers=headers,
        ) as response:
            response.raise_for_status()
            event_name = ""
            for line in response.iter_lines():
                if line.startswith("event:"):
                    event_name = line.removeprefix("event:").strip()
                elif line.startswith("data:"):
                    data = json.loads(line.removeprefix("data:").strip())
                    events.append((event_name, data))

        names = [name for name, _ in events]
        if not names or names[0] != "meta" or names[-1] != "done":
            print(f"unexpected events: {names}", file=sys.stderr)
            return 1
        text = "".join(data["text"] for name, data in events if name == "delta")
        if not text:
            print("empty assistant text", file=sys.stderr)
            return 1
        print(f"stream ok: {len(events)} events, {len(text)} chars")

        messages = client.get(
            f"{base}/conversations/{conversation_id}/messages", headers=headers
        )
        messages.raise_for_status()
        if len(messages.json()["items"]) != 2:
            print("messages were not persisted", file=sys.stderr)
            return 1

        usage = client.get(f"{base}/usage/summary", headers=headers)
        usage.raise_for_status()
        print(f"usage ok: {usage.json()}")

        client.delete(f"{base}/conversations/{conversation_id}", headers=headers)
        print("SMOKE OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
