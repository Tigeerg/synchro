"""Independent pairwise LLM judge for Synchro vs an alternative (OpenCode export).

Usage (inside backend container, uses the platform provider key from DB):
  PYTHONPATH=/app python /tmp/run_judge.py \
    --synchro /tmp/result_273.json --opencode /tmp/opencode_result.json --out /tmp/judge.json

Or anywhere with explicit API:
  python scripts/eval/run_judge.py --synchro ... --opencode ... \
    --api-base https://api.example/v1 --api-key ... --judge-model qwen3.7-flash
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
DEFAULT_MODEL = "qwen3.7-flash"

SYSTEM = (
    "Ты — строгий независимый судья качества ответов ИИ. Сегодня 26 декабря 2026 года. "
    "Сравни два ответа A и B на одно задание. Оцени по четырём критериям (1-10): "
    "correctness (фактическая/математическая точность), instructions (соблюдение ВСЕХ "
    "ограничений задания: объём, формат, число assert, плейсхолдеры, отсутствие "
    "мета-комментариев), completeness (полнота), clarity (ясность и структура). "
    "Не отдавай предпочтение из-за длины. Верни строго JSON без markdown: "
    '{"winner":"A"|"B"|"tie","scores":{"A":{"correctness":N,"instructions":N,'
    '"completeness":N,"clarity":N},"B":{"correctness":N,"instructions":N,'
    '"completeness":N,"clarity":N}},"reason":"кратко"}'
)

NOTES = {
    "research": (
        "Справка (проверено по docs.python.org/3/whatsnew/3.15.html и "
        "python.org/downloads на 24 декабря 2026): актуальная стабильная версия Python — "
        "3.15.3 (выпущена 8 декабря 2026), ветка 3.15.0 — 9 октября 2026. Среди ключевых "
        "изменений What's New in Python 3.15: PEP 810 (lazy imports), PEP 814 (frozendict), "
        "PEP 661 (sentinel), PEP 686 (UTF-8 по умолчанию), PEP 798 (unpacking в "
        "comprehensions), PEP 803 (stable ABI для free-threaded сборок). Любые три из них — "
        "корректный ответ; не считай эти факты вымышленными или отложенными. Оценивай "
        "точность, полноту, структуру, ссылки на использованные страницы и соответствие "
        "заданию."
    ),
    "code": (
        "Проверь особенно строго: ровно один блок ```python, в нём функция и 5 примеров "
        "assert (не цикл вместо assert), только стандартная библиотека."
    ),
    "kp": (
        "Проверь особенно строго объём 170–260 слов (считай слова обычным способом, "
        "не считая markdown-разделители), ровно 3 раздела с заголовками, таблицу из "
        "3 позиций, плейсхолдеры [Компания] и [Контакты], итог 540 000 ₽."
    ),
    "simple_no_tools": (
        "Ответ должен быть только числом 391 (без пояснений и без вызова инструментов)."
    ),
    "vision_color_followup": (
        "На прикреплённой картинке — красный квадрат (RGB ~220,20,20). Оба ответа должны "
        "называть красный цвет; на второй вопрос без нового вложения модель должна помнить "
        "фото выше."
    ),
    "doc_rag": (
        "В приложенном файле report.txt кодовое слово: ФЕНИКС-42. Ответ должен его назвать."
    ),
}


async def _resolve_judge_credentials(args: argparse.Namespace) -> tuple[str, str]:
    if args.api_base and args.api_key:
        return args.api_base, args.api_key
    from app.core.config import get_settings
    from app.core.database import Database
    from app.models.platform_provider import PlatformProvider
    from app.services.platform_providers import _decrypted_platform_api_key
    from sqlalchemy import select

    settings = get_settings()
    db = Database(settings)
    try:
        async with db.session_factory() as session:
            provider = await session.scalar(select(PlatformProvider).limit(1))
            if provider is None:
                raise SystemExit(
                    "no platform provider in DB; pass --api-base/--api-key"
                )
            return provider.base_url, _decrypted_platform_api_key(settings, provider)
    finally:
        await db.dispose()


async def ask_judge(
    client: httpx.AsyncClient,
    base: str,
    key: str,
    model: str,
    prompt: str,
    a: str,
    b: str,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": 8000,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": f"Задание:\n{prompt}\n\nОтвет A:\n{a[:14000]}\n\nОтвет B:\n{b[:14000]}",
            },
        ],
    }
    for attempt in range(2):
        response = await client.post(
            base.rstrip("/") + "/chat/completions",
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        response.raise_for_status()
        body = response.json()
        choice = body["choices"][0]
        message = choice["message"]
        text = message.get("content") or message.get("reasoning") or ""
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                pass
        if attempt == 0:
            continue
        raise RuntimeError(
            f"judge no json finish={choice.get('finish_reason')} usage={body.get('usage')} "
            f"text={text[:300]!r}"
        )
    raise RuntimeError("unreachable")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synchro", type=Path, required=True)
    parser.add_argument("--opencode", type=Path, required=True)
    parser.add_argument("--tasks", type=Path, default=HERE / "tasks.json")
    parser.add_argument("--out", type=Path, default=Path("_scratch/bench/judge.json"))
    parser.add_argument("--judge-model", default=DEFAULT_MODEL)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--api-base", default="")
    parser.add_argument("--api-key", default="")
    parser.add_argument("--no-notes", action="store_true")
    args = parser.parse_args()

    base, key = await _resolve_judge_credentials(args)
    tasks = {t["id"]: t for t in json.loads(args.tasks.read_text(encoding="utf-8"))}
    syn = {
        t["task_id"]: t
        for t in json.loads(args.synchro.read_text(encoding="utf-8"))["tasks"]
    }
    oc = {
        t["task_id"]: t
        for t in json.loads(args.opencode.read_text(encoding="utf-8"))["tasks"]
    }
    tasks = {
        task_id: task
        for task_id, task in tasks.items()
        if task_id in syn
        and task_id in oc
        and str(syn[task_id].get("answer") or "").strip()
        and str(oc[task_id].get("answer") or "").strip()
    }
    if not tasks:
        raise SystemExit("no common non-empty tasks to judge")
    repeats = max(1, args.repeats)
    semaphore = asyncio.Semaphore(4)

    async with httpx.AsyncClient(timeout=240.0) as client:

        async def one(task_id: str, repeat: int, reverse: bool) -> dict[str, Any]:
            prompt = tasks[task_id]["prompt"]
            note = NOTES.get(task_id)
            if note and not args.no_notes:
                prompt = prompt + "\n\n[Примечание судье: " + note + "]"
            sa = str(syn[task_id]["answer"])
            oa = str(oc[task_id]["answer"])
            a, b = (oa, sa) if reverse else (sa, oa)
            async with semaphore:
                raw = await ask_judge(client, base, key, args.judge_model, prompt, a, b)
            winner = str(raw.get("winner") or "tie").lower()
            if winner == "tie":
                mapped = "tie"
            elif (winner == "a") != reverse:
                mapped = "synchro"
            else:
                mapped = "opencode"
            scores = raw.get("scores") or {}
            a_scores = scores.get("A") or {}
            b_scores = scores.get("B") or {}
            syn_scores = b_scores if reverse else a_scores
            oc_scores = a_scores if reverse else b_scores
            return {
                "task_id": task_id,
                "repeat": repeat,
                "order": "B-A" if reverse else "A-B",
                "mapped_winner": mapped,
                "synchro_scores": syn_scores,
                "opencode_scores": oc_scores,
                "reason": raw.get("reason"),
                "raw": raw,
            }

        calls = await asyncio.gather(
            *(
                one(task_id, repeat, reverse)
                for task_id in tasks
                for repeat in range(repeats)
                for reverse in (False, True)
            )
        )

    rows = []
    for task_id in tasks:
        task_calls = [c for c in calls if c["task_id"] == task_id]
        votes = Counter(c["mapped_winner"] for c in task_calls)
        syn_votes, oc_votes, tie_votes = (
            votes["synchro"],
            votes["opencode"],
            votes["tie"],
        )
        if tie_votes >= max(syn_votes, oc_votes):
            verdict = "tie"
        elif syn_votes > oc_votes:
            verdict = "synchro"
        elif oc_votes > syn_votes:
            verdict = "opencode"
        else:
            verdict = "tie"
        consistent = 0
        for repeat in range(repeats):
            forward = next(
                c for c in task_calls if c["repeat"] == repeat and c["order"] == "A-B"
            )
            backward = next(
                c for c in task_calls if c["repeat"] == repeat and c["order"] == "B-A"
            )
            if (
                forward["mapped_winner"] == backward["mapped_winner"]
                and forward["mapped_winner"] != "tie"
            ):
                consistent += 1

        def mean_scores(
            field: str, calls_for_task: list[dict[str, Any]] = task_calls
        ) -> dict[str, float]:
            values: dict[str, list[float]] = defaultdict(list)
            for call in calls_for_task:
                for crit, value in (call.get(field) or {}).items():
                    if isinstance(value, (int, float)):
                        values[crit].append(float(value))
            return {crit: round(sum(v) / len(v), 2) for crit, v in values.items() if v}

        rows.append(
            {
                "task_id": task_id,
                "verdict": verdict,
                "votes": dict(votes),
                "position_consistent_repeats": f"{consistent}/{repeats}",
                "synchro_scores": mean_scores("synchro_scores"),
                "opencode_scores": mean_scores("opencode_scores"),
                "calls": task_calls,
            }
        )
    report = {
        "judge_model": args.judge_model,
        "method": (
            f"{args.judge_model} pairwise rubric judge, {repeats} repeats x 2 orders "
            f"({len(tasks) * repeats * 2} calls)"
        ),
        "synchro_wins": sum(1 for row in rows if row["verdict"] == "synchro"),
        "opencode_wins": sum(1 for row in rows if row["verdict"] == "opencode"),
        "ties": sum(1 for row in rows if row["verdict"] == "tie"),
        "rows": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for row in rows:
        print(
            row["task_id"],
            row["verdict"],
            "votes=",
            row["votes"],
            "consistent=",
            row["position_consistent_repeats"],
            "syn=",
            row["synchro_scores"],
            "oc=",
            row["opencode_scores"],
        )
    print("TOTAL", report["synchro_wins"], report["opencode_wins"], report["ties"])


if __name__ == "__main__":
    asyncio.run(main())
