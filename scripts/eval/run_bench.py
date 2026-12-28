"""Run the deterministic Synchro agent benchmark against a running API.

Works in two modes:
  * inside the backend container (default): uses the app DB/settings to mint an
    owner access token;
  * anywhere: pass ``--token`` or set ``SYNCHRO_BENCH_TOKEN``.

Tasks live in ``scripts/eval/tasks.json``; a task may define a single ``prompt``
or multi-turn ``turns`` and upload ``fixtures`` before the first turn.

Example (inside the backend container):
  PYTHONPATH=/app python /tmp/run_bench.py --out-dir /tmp/bench --repeats 3
"""

from __future__ import annotations

import argparse
import asyncio
import json
import mimetypes
import os
import time
from pathlib import Path
from typing import Any

import httpx

DEFAULT_MODEL = "deepseek-v4.1-flash-1214"
DEFAULT_BASE_URL = "http://127.0.0.1:8000/api/v1"
HERE = Path(__file__).resolve().parent


def parse_events(lines: list[str]) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    name = ""
    data = ""
    for line in lines:
        if not line:
            if name and data:
                try:
                    events.append((name, json.loads(data)))
                except ValueError:
                    pass
            name = ""
            data = ""
        elif line.startswith("event:"):
            name = line.removeprefix("event:").strip()
        elif line.startswith("data:"):
            data += line.removeprefix("data:").strip()
    if name and data:
        try:
            events.append((name, json.loads(data)))
        except ValueError:
            pass
    return events


async def _make_headers(token: str | None) -> dict[str, str]:
    if token:
        return {"Authorization": f"Bearer {token}"}
    token = os.environ.get("SYNCHRO_BENCH_TOKEN", "").strip()
    if token:
        return {"Authorization": f"Bearer {token}"}
    # Inside the backend container: mint an owner token from the app database.
    from app.core.config import get_settings
    from app.core.database import Database
    from app.core.security import create_token_pair
    from app.models.user import User
    from sqlalchemy import select

    settings = get_settings()
    db = Database(settings)
    try:
        async with db.session_factory() as session:
            owner = await session.scalar(select(User).where(User.is_owner.is_(True)))
            if owner is None:
                raise SystemExit("no owner user in database; pass --token instead")
            tokens = create_token_pair(owner.id, owner.refresh_version, settings)
            return {"Authorization": f"Bearer {tokens.access_token}"}
    finally:
        await db.dispose()


async def _upload_fixtures(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    conversation_id: str,
    fixtures: list[dict[str, Any]],
    tasks_dir: Path,
) -> list[dict[str, Any]]:
    uploaded: list[dict[str, Any]] = []
    for fixture in fixtures:
        rel = Path(str(fixture["path"]))
        path = rel if rel.is_absolute() else tasks_dir / rel
        data = path.read_bytes()
        name = str(fixture.get("name") or path.name)
        mime = str(
            fixture.get("mime")
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream"
        )
        response = await client.post(
            f"/conversations/{conversation_id}/attachments/upload",
            files={"file": (name, data, mime)},
            headers=headers,
        )
        response.raise_for_status()
        uploaded.append(response.json())
    return uploaded


async def _wait_fixtures_ready(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    conversation_id: str,
    uploaded: list[dict[str, Any]],
    *,
    timeout: float = 20.0,
) -> None:
    """Wait until text/document fixtures are extracted (images need no extract)."""
    pending_ids = {
        str(item["id"])
        for item in uploaded
        if not str(item.get("mime") or "").lower().startswith("image/")
    }
    if not pending_ids:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = await client.get(
                f"/conversations/{conversation_id}/attachments", headers=headers
            )
            items = (
                response.json().get("items") or []
                if response.status_code == 200
                else []
            )
        except httpx.HTTPError:
            items = []
        statuses = {
            str(item["id"]): str(item.get("extract_status") or "") for item in items
        }
        if all(
            statuses.get(item_id) in {"ready", "failed", "unsupported"}
            for item_id in pending_ids
        ):
            return
        await asyncio.sleep(0.4)


async def _upload_project_files(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    project_id: str,
    files: list[dict[str, Any]],
    tasks_dir: Path,
) -> list[dict[str, Any]]:
    uploaded: list[dict[str, Any]] = []
    for fixture in files:
        rel = Path(str(fixture["path"]))
        path = rel if rel.is_absolute() else tasks_dir / rel
        data = path.read_bytes()
        name = str(fixture.get("name") or path.name)
        mime = str(
            fixture.get("mime")
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream"
        )
        response = await client.post(
            f"/projects/{project_id}/files",
            files={"file": (name, data, mime)},
            headers=headers,
        )
        response.raise_for_status()
        uploaded.append(response.json())
    return uploaded


async def _wait_project_files_ready(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    project_id: str,
    uploaded: list[dict[str, Any]],
    *,
    timeout: float = 20.0,
) -> None:
    pending = {
        str(item["id"])
        for item in uploaded
        if not str(item.get("mime") or "").lower().startswith("image/")
    }
    if not pending:
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = await client.get(
                f"/projects/{project_id}/files", headers=headers
            )
            items = (
                response.json().get("items") or []
                if response.status_code == 200
                else []
            )
        except httpx.HTTPError:
            items = []
        statuses = {
            str(item["id"]): str(item.get("extract_status") or "") for item in items
        }
        if all(
            statuses.get(item_id) in {"ready", "failed", "unsupported"}
            for item_id in pending
        ):
            return
        await asyncio.sleep(0.4)


async def _snapshot_project_files(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    project_id: str,
) -> dict[str, str]:
    """Download current text files of the project for deterministic checks."""
    snapshot: dict[str, str] = {}
    try:
        response = await client.get(f"/projects/{project_id}/files", headers=headers)
        if response.status_code != 200:
            return snapshot
        items = response.json().get("items") or []
    except httpx.HTTPError:
        return snapshot
    text_ext = {".py", ".pyi", ".txt", ".md", ".json", ".yaml", ".yml", ".toml"}
    for item in items:
        path = str(item.get("path") or item.get("name") or "")
        if Path(path).suffix.lower() not in text_ext:
            continue
        try:
            dl = await client.get(
                f"/projects/{project_id}/files/{item['id']}", headers=headers
            )
            if dl.status_code == 200:
                snapshot[path] = dl.content.decode("utf-8", errors="replace")
        except httpx.HTTPError:
            continue
    return snapshot


async def _download_attachments(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    conversation_id: str,
    attachments: list[dict[str, Any]],
    files_dir: Path,
    task_id: str,
) -> list[str]:
    saved: list[str] = []
    if not attachments:
        return saved
    files_dir.mkdir(parents=True, exist_ok=True)
    for index, att in enumerate(attachments):
        name = Path(str(att.get("name") or f"attachment_{index}")).name
        target = files_dir / f"{task_id}_{index}_{name}"
        try:
            dl = await client.get(
                f"/conversations/{conversation_id}/attachments/{att['id']}/download",
                headers=headers,
            )
            if dl.status_code == 200:
                target.write_bytes(dl.content)
                saved.append(str(target.resolve()))
        except httpx.HTTPError:
            continue
    return saved


async def run_task(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    task: dict[str, Any],
    *,
    model: str,
    tasks_dir: Path,
    files_dir: Path,
) -> dict[str, Any]:
    task_id = str(task["id"])
    started = time.perf_counter()
    project_id: str | None = None
    project_files: dict[str, str] = {}
    if task.get("project"):
        project_resp = await client.post(
            "/projects", json=task["project"], headers=headers
        )
        project_resp.raise_for_status()
        project_id = project_resp.json()["id"]
        for permission in task.get("project_permissions") or []:
            perm_resp = await client.put(
                f"/projects/{project_id}/permissions",
                json=permission,
                headers=headers,
            )
            perm_resp.raise_for_status()
        if task.get("project_files"):
            uploaded_project = await _upload_project_files(
                client, headers, project_id, list(task["project_files"]), tasks_dir
            )
            await _wait_project_files_ready(
                client, headers, project_id, uploaded_project
            )
    conv_payload: dict[str, Any] = {"title": f"eval {task_id}", "model": model}
    if project_id is not None:
        conv_payload["project_id"] = project_id
    if task.get("preset_key"):
        conv_payload["preset_key"] = str(task["preset_key"])
    if task.get("agent_key"):
        conv_payload["agent_key"] = str(task["agent_key"])
    try:
        created = await client.post(
            "/conversations", json=conv_payload, headers=headers
        )
        if created.status_code >= 400:
            raise RuntimeError(
                f"conversation create failed ({created.status_code}): {created.text[:500]}"
            )
    except Exception:
        if project_id is not None:
            try:
                await client.delete(f"/projects/{project_id}", headers=headers)
            except httpx.HTTPError:
                pass
        raise
    conv_id = created.json()["id"]

    uploaded: list[dict[str, Any]] = []
    stream_errors: list[str] = []
    try:
        if task.get("fixtures"):
            uploaded = await _upload_fixtures(
                client, headers, conv_id, list(task["fixtures"]), tasks_dir
            )
            await _wait_fixtures_ready(client, headers, conv_id, uploaded)
        prompts = list(task.get("turns") or [task["prompt"]])
        tool_names: list[str] = []
        tool_failures: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        usage = {"input_tokens": 0, "output_tokens": 0, "cost_rub": 0.0}
        turn_answers: list[str] = []
        reasoning_chars = 0
        meta_model = model
        events_count = 0
        for prompt in prompts:
            lines: list[str] = []
            stream_error: str | None = None
            try:
                async with client.stream(
                    "POST",
                    f"/conversations/{conv_id}/messages/stream",
                    json={"content": prompt},
                    headers=headers,
                ) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        lines.append(line)
            except Exception as exc:  # noqa: BLE001 - report the failed turn
                stream_error = f"{type(exc).__name__}: {exc}"
            if stream_error:
                stream_errors.append(stream_error)
                errors.append({"code": "stream_error", "message": stream_error})
            events = parse_events(lines)
            events_count += len(events)
            answer = ""
            for kind, data in events:
                if kind == "delta":
                    answer += str(data.get("text") or "")
                elif kind == "replace":
                    answer = str(data.get("text") or "")
                elif kind == "reasoning":
                    reasoning_chars += len(str(data.get("text") or ""))
                elif kind == "tool":
                    if data.get("phase") == "done" and data.get("skill"):
                        tool_names.append(str(data["skill"]))
                        if data.get("status") not in (None, "ok", "pending"):
                            tool_failures.append(
                                {
                                    "skill": str(data["skill"]),
                                    "status": str(data.get("status")),
                                    "summary": str(data.get("summary") or "")[:200],
                                }
                            )
                elif kind == "meta":
                    meta_model = data.get("model") or meta_model
                elif kind == "done":
                    turn_usage = data.get("usage") or {}
                    for key in ("input_tokens", "output_tokens", "cost_rub"):
                        value = turn_usage.get(key)
                        if isinstance(value, (int, float)):
                            usage[key] += value
                elif kind == "error":
                    errors.append(data)
            turn_answers.append(answer.strip())

        elapsed = round(time.perf_counter() - started, 2)
        attachments: list[dict[str, Any]] = []
        try:
            att_resp = await client.get(
                f"/conversations/{conv_id}/attachments", headers=headers
            )
            if att_resp.status_code == 200:
                attachments = att_resp.json().get("items") or []
        except httpx.HTTPError:
            pass
        saved_files = await _download_attachments(
            client, headers, conv_id, attachments, files_dir, task_id
        )
        if project_id is not None:
            project_files = await _snapshot_project_files(client, headers, project_id)
    finally:
        try:
            await client.delete(f"/conversations/{conv_id}", headers=headers)
        except httpx.HTTPError:
            pass
        if project_id is not None:
            try:
                await client.delete(f"/projects/{project_id}", headers=headers)
            except httpx.HTTPError:
                pass

    answer = "\n\n---\n\n".join(turn_answers).strip()
    result = {
        "task_id": task_id,
        "title": task.get("title") or task_id,
        "conversation_id": conv_id,
        "requested_model": model,
        "elapsed_seconds": elapsed,
        "stream_error": stream_errors[0] if stream_errors else None,
        "errors": errors,
        "answer": answer,
        "turn_answers": turn_answers,
        "delta_text": answer,
        "reasoning_chars": reasoning_chars,
        "model": meta_model,
        "usage": usage,
        "tool_names": tool_names,
        "tool_failures": tool_failures,
        "attachments": attachments,
        "uploaded_fixtures": uploaded,
        "saved_files": saved_files,
        "project_files": project_files,
        "events_count": events_count,
        "checks": task.get("checks") or {},
        "trajectory": task.get("trajectory") or {},
    }
    print(
        json.dumps(
            {
                "task": task_id,
                "elapsed": elapsed,
                "model": meta_model,
                "tools": tool_names,
                "failures": tool_failures,
                "in": usage.get("input_tokens"),
                "out": usage.get("output_tokens"),
                "cost": usage.get("cost_rub"),
                "errors": errors,
                "attachments": [a.get("name") for a in attachments],
                "answer_len": len(answer),
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    return result


async def run_repeat(
    *,
    base_url: str,
    headers: dict[str, str],
    tasks: list[dict[str, Any]],
    model: str,
    tasks_dir: Path,
    out_dir: Path,
    files_dir: Path,
) -> dict[str, Any]:
    results = []
    async with httpx.AsyncClient(base_url=base_url, timeout=240.0) as client:
        for task in tasks:
            results.append(
                await run_task(
                    client,
                    headers,
                    task,
                    model=model,
                    tasks_dir=tasks_dir,
                    files_dir=files_dir,
                )
            )
    return {
        "model": model,
        "task_ids": [str(task["id"]) for task in tasks],
        "tasks": results,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--tasks", type=Path, default=HERE / "tasks.json")
    parser.add_argument("--out-dir", type=Path, default=Path("_scratch/bench/eval_out"))
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--task", action="append", dest="task_ids", default=[])
    parser.add_argument("--token", default=None)
    args = parser.parse_args()

    tasks = json.loads(args.tasks.read_text(encoding="utf-8"))
    if args.task_ids:
        wanted = set(args.task_ids)
        tasks = [task for task in tasks if task["id"] in wanted]
    if not tasks:
        raise SystemExit("no tasks selected")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    headers = await _make_headers(args.token)
    for repeat in range(1, max(1, args.repeats) + 1):
        files_dir = args.out_dir / f"files_r{repeat}"
        report = await run_repeat(
            base_url=args.base_url,
            headers=headers,
            tasks=tasks,
            model=args.model,
            tasks_dir=args.tasks.parent,
            out_dir=args.out_dir,
            files_dir=files_dir,
        )
        path = args.out_dir / f"result_r{repeat}.json"
        path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if args.repeats == 1:
            (args.out_dir / "result.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        print(f"wrote {path}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
