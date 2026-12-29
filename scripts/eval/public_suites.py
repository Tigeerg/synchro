"""Ready-made public benchmarks for Synchro: IFEval (instruction following) and FRAMES (multi-hop factuality).

Prepare a task file, run it with ``run_bench.py``, then score the result:

  python scripts/eval/public_suites.py prepare-ifeval --out _scratch/public/ifeval_tasks.json --limit 30
  python scripts/eval/public_suites.py prepare-frames --out _scratch/public/frames_tasks.json --limit 25
  python scripts/eval/public_suites.py evaluate-ifeval --result _scratch/public/ifeval_out/result_r1.json
  python scripts/eval/public_suites.py evaluate-frames --result _scratch/public/frames_out/result_r1.json

Datasets:
  * google/IFEval (Apache-2.0): 541 prompts, heuristic instruction checks.
  * google/frames-benchmark (Apache-2.0): 824 multi-hop questions; graded with a pinned LLM judge.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any

import httpx

HERE = Path(__file__).resolve().parent
DEFAULT_CACHE = HERE.parents[1] / "_scratch" / "public_evals"
IFEval_URL = (
    "https://huggingface.co/datasets/google/IFEval/resolve/main/ifeval_input_data.jsonl"
)
FRAMES_URL = (
    "https://huggingface.co/datasets/google/frames-benchmark/resolve/main/test.tsv"
)
DEFAULT_FRAMES_JUDGE = "qwen3.7-flash"

WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁё0-9]+(?:[\-'’][A-Za-zА-Яа-яЁё0-9]+)*")
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]+(?:[\"'”’)]*)|\S[^.!?]*$")
PLACEHOLDER_RE = re.compile(r"\[[^\[\]\n]+\]")
HIGHLIGHT_RE = re.compile(r"\*[^*\n]+\*")
BULLET_RE = re.compile(r"^\s*[*\-•]\s+\S", re.MULTILINE)
TITLE_RE = re.compile(r"<<[^<>\n]+>>")
LANG_SCRIPTS: dict[str, tuple[int, int]] = {
    "ar": (0x0600, 0x06FF),
    "fa": (0x0600, 0x06FF),
    "ur": (0x0600, 0x06FF),
    "bg": (0x0400, 0x04FF),
    "ru": (0x0400, 0x04FF),
    "bn": (0x0980, 0x09FF),
    "gu": (0x0A80, 0x0AFF),
    "hi": (0x0900, 0x097F),
    "mr": (0x0900, 0x097F),
    "ne": (0x0900, 0x097F),
    "kn": (0x0C80, 0x0CFF),
    "pa": (0x0A00, 0x0A7F),
    "ta": (0x0B80, 0x0BFF),
    "te": (0x0C00, 0x0C7F),
    "th": (0x0E00, 0x0E7F),
    "ko": (0xAC00, 0xD7AF),
}
LANG_STOPWORDS: dict[str, tuple[str, ...]] = {
    "de": ("der", "die", "das", "und", "nicht", "ich", "sie", "mit"),
    "fi": ("ja", "ei", "on", "se", "että", "minä", "sinä", "mutta"),
    "it": ("il", "la", "che", "non", "per", "una", "sono", "questo"),
    "pt": ("que", "não", "uma", "para", "com", "como", "mais", "você"),
    "sw": ("na", "ni", "kwa", "wa", "katika", "kama", "hii", "la"),
    "vi": ("và", "của", "không", "là", "cho", "một", "những", "người"),
}


def download_cached(url: str, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.stat().st_size == 0:
        with urllib.request.urlopen(url, timeout=60) as response:
            target.write_bytes(response.read())
    return target


def load_ifeval(cache_dir: Path) -> list[dict[str, Any]]:
    path = download_cached(IFEval_URL, cache_dir / "ifeval_input_data.jsonl")
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_frames(cache_dir: Path) -> list[dict[str, Any]]:
    path = download_cached(FRAMES_URL, cache_dir / "frames_test.tsv")
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        rows: list[dict[str, Any]] = []
        for index, row in enumerate(reader):
            rows.append(
                {
                    "index": index,
                    "prompt": row.get("Prompt") or "",
                    "answer": row.get("Answer") or "",
                    "reasoning_types": row.get("reasoning_types") or "",
                    "wiki_links": row.get("wiki_links") or "",
                }
            )
        return rows


def _sample(items: list[Any], limit: int, seed: int) -> list[Any]:
    if not limit or limit >= len(items):
        return list(items)
    return random.Random(seed).sample(items, limit)


def build_ifeval_tasks(
    rows: list[dict[str, Any]], *, limit: int = 0, seed: int = 42
) -> list[dict[str, Any]]:
    selected = sorted(_sample(rows, limit, seed), key=lambda row: int(row["key"]))
    tasks: list[dict[str, Any]] = []
    for row in selected:
        tasks.append(
            {
                "id": f"ifeval_{row['key']}",
                "title": "IFEval #"
                + str(row["key"])
                + ": "
                + ", ".join(row["instruction_id_list"])[:120],
                "prompt": row["prompt"],
                "checks": {},
                "trajectory": {"no_tool_failures": True},
            }
        )
    return tasks


def build_frames_tasks(
    rows: list[dict[str, Any]], *, limit: int = 0, seed: int = 42
) -> list[dict[str, Any]]:
    selected = _sample(rows, limit, seed)
    tasks: list[dict[str, Any]] = []
    for row in selected:
        prompt = str(row["prompt"]).strip()
        tasks.append(
            {
                "id": f"frames_{row['index']}",
                "title": prompt[:90],
                "prompt": prompt,
                "checks": {},
                "trajectory": {"no_tool_failures": True},
            }
        )
    return tasks


def _words(text: str) -> list[str]:
    return WORD_RE.findall(text)


def _paragraphs(text: str) -> list[str]:
    if "***" in text:
        parts = re.split(r"\s*\*\*\*\s*", text)
    else:
        parts = re.split(r"\n\s*\n+", text.strip())
    return [part.strip() for part in parts if part.strip()]


def _sentences(text: str) -> list[str]:
    return [item.strip() for item in SENTENCE_RE.findall(text) if item.strip()]


def _relation_ok(count: int, relation: str | None, threshold: int) -> bool:
    rel = (relation or "at least").lower()
    if "less than" in rel:
        return count < threshold
    if "more than" in rel:
        return count > threshold
    return count >= threshold


def _count_relation(
    prompt: str, count: int, expected: int, relation: str | None
) -> bool:
    if relation:
        return _relation_ok(count, relation, expected)
    low = prompt.lower()
    if "at least" in low or "more than" in low or "or more" in low:
        return _relation_ok(count, "at least", expected)
    if "less than" in low or "fewer than" in low or "at most" in low:
        if "at most" in low:
            return count <= expected
        return count < expected
    return count == expected


def _language_ok(text: str, language: str) -> bool:
    lang = language.lower()
    low = text.lower()
    if lang in ("en",):
        return bool(re.search(r"\b(the|and|is|are|of|to|in|that|it|you)\b", low))
    if lang in LANG_SCRIPTS:
        start, end = LANG_SCRIPTS[lang]
        total = sum(1 for char in text if char.isalpha())
        in_script = sum(1 for char in text if start <= ord(char) <= end)
        return total == 0 or in_script >= max(1, int(total * 0.35))
    words = set(_words(low))
    return len(words.intersection(LANG_STOPWORDS.get(lang, ()))) >= 2


def check_ifeval_instruction(
    instruction: str, kwargs: dict[str, Any], answer: str, prompt: str
) -> bool:
    """Evaluate one IFEval instruction with deterministic heuristics."""
    text = answer.strip()
    low = text.lower()
    if not text:
        return False
    if instruction == "punctuation:no_comma":
        return "," not in text
    if instruction == "change_case:english_capital":
        letters = [char for char in text if char.isalpha() and ord(char) < 128]
        return bool(letters) and all(char.isupper() for char in letters)
    if instruction == "change_case:english_lowercase":
        letters = [char for char in text if char.isalpha() and ord(char) < 128]
        return bool(letters) and all(char.islower() for char in letters)
    if instruction == "change_case:capital_word_frequency":
        count = sum(1 for word in _words(text) if len(word) > 1 and word.isupper())
        return _relation_ok(
            count,
            kwargs.get("capital_relation"),
            int(kwargs.get("capital_frequency") or 0),
        )
    if instruction == "keywords:existence":
        return all(str(word).lower() in low for word in kwargs.get("keywords") or [])
    if instruction == "keywords:forbidden_words":
        return all(
            not re.search(rf"(?<!\w){re.escape(str(word).lower())}(?!\w)", low)
            for word in kwargs.get("forbidden_words") or []
        )
    if instruction == "keywords:frequency":
        keyword = str(kwargs.get("keyword") or "").lower()
        count = len(re.findall(rf"(?<!\w){re.escape(keyword)}(?!\w)", low))
        return _relation_ok(
            count, kwargs.get("relation"), int(kwargs.get("frequency") or 0)
        )
    if instruction == "keywords:letter_frequency":
        letter = str(kwargs.get("letter") or "").lower()
        count = low.count(letter)
        return _relation_ok(
            count, kwargs.get("let_relation"), int(kwargs.get("let_frequency") or 0)
        )
    if instruction == "length_constraints:number_words":
        return _relation_ok(
            len(_words(text)), kwargs.get("relation"), int(kwargs.get("num_words") or 0)
        )
    if instruction == "length_constraints:number_sentences":
        return _relation_ok(
            len(_sentences(text)),
            kwargs.get("relation"),
            int(kwargs.get("num_sentences") or 0),
        )
    if instruction == "length_constraints:number_paragraphs":
        return _count_relation(
            prompt, len(_paragraphs(text)), int(kwargs.get("num_paragraphs") or 0), None
        )
    if instruction == "length_constraints:nth_paragraph_first_word":
        paragraphs = _paragraphs(text)
        if len(paragraphs) != int(kwargs.get("num_paragraphs") or 0):
            return False
        index = int(kwargs.get("nth_paragraph") or 1) - 1
        if index < 0 or index >= len(paragraphs):
            return False
        words = _words(paragraphs[index])
        first = words[0].lower() if words else ""
        return first == str(kwargs.get("first_word") or "").lower()
    if instruction == "detectable_format:number_bullet_lists":
        count = len(BULLET_RE.findall(text))
        return _count_relation(prompt, count, int(kwargs.get("num_bullets") or 0), None)
    if instruction == "detectable_format:number_highlighted_sections":
        count = len(HIGHLIGHT_RE.findall(text))
        return count >= int(kwargs.get("num_highlights") or 0)
    if instruction == "detectable_content:number_placeholders":
        count = len(PLACEHOLDER_RE.findall(text))
        return count >= int(kwargs.get("num_placeholders") or 0)
    if instruction == "detectable_format:multiple_sections":
        splitter = str(kwargs.get("section_spliter") or "SECTION")
        count = len(
            re.findall(rf"{re.escape(splitter)}\s*\d+", text, flags=re.IGNORECASE)
        )
        return count >= int(kwargs.get("num_sections") or 0)
    if instruction == "detectable_format:title":
        return bool(TITLE_RE.search(text))
    if instruction == "detectable_format:json_format":
        candidate = text
        if candidate.startswith("```"):
            candidate = re.sub(r"^```(?:json)?\s*", "", candidate, flags=re.IGNORECASE)
            candidate = re.sub(r"\s*```$", "", candidate)
        try:
            json.loads(candidate)
        except (ValueError, TypeError):
            return False
        return True
    if instruction == "detectable_format:constrained_response":
        allowed = (
            "my answer is yes.",
            "my answer is no.",
            "my answer is maybe.",
        )
        return any(phrase in low for phrase in allowed)
    if instruction == "detectable_content:postscript":
        marker = str(kwargs.get("postscript_marker") or "P.S.")
        return marker.lower() in low
    if instruction == "combination:repeat_prompt":
        repeated = str(kwargs.get("prompt_to_repeat") or "").strip()
        if not repeated:
            return False
        position = text.find(repeated)
        if position < 0:
            return False
        return bool(text[position + len(repeated) :].strip())
    if instruction == "combination:two_responses":
        parts = [part.strip() for part in text.split("******")]
        return (
            len(parts) >= 2
            and bool(parts[0])
            and bool(parts[1])
            and parts[0] != parts[1]
        )
    if instruction == "startend:end_checker":
        phrase = str(kwargs.get("end_phrase") or "").strip().lower()
        return bool(phrase) and low.rstrip("\"'”’").endswith(phrase)
    if instruction == "startend:quotation":
        return len(text) >= 2 and text[0] in '"“' and text[-1] in '"”'
    if instruction == "language:response_language":
        return _language_ok(text, str(kwargs.get("language") or ""))
    # Unknown instructions fail loudly in details so the suite can be extended.
    return False


def evaluate_ifeval_result(
    result: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    limit_instructions: bool = False,
) -> dict[str, Any]:
    by_key = {int(row["key"]): row for row in rows}
    task_rows: list[dict[str, Any]] = []
    instruction_counts: dict[str, list[bool]] = defaultdict(list)
    for item in result.get("tasks") or []:
        task_id = str(item.get("task_id") or "")
        match = re.fullmatch(r"ifeval_(\d+)", task_id)
        if not match:
            continue
        key = int(match.group(1))
        source = by_key.get(key)
        if source is None:
            continue
        answer = str(item.get("answer") or "")
        details: list[dict[str, Any]] = []
        for instruction, kwargs in zip(
            source.get("instruction_id_list") or [],
            source.get("kwargs") or [],
            strict=True,
        ):
            passed = check_ifeval_instruction(
                str(instruction),
                dict(kwargs or {}),
                answer,
                str(source.get("prompt") or ""),
            )
            details.append({"instruction": str(instruction), "passed": passed})
            instruction_counts[str(instruction)].append(passed)
        prompt_passed = bool(details) and all(item["passed"] for item in details)
        task_rows.append(
            {
                "task_id": task_id,
                "key": key,
                "prompt_passed": prompt_passed,
                "instructions_passed": sum(1 for item in details if item["passed"]),
                "instructions_total": len(details),
                "elapsed_seconds": item.get("elapsed_seconds"),
                "answer_len": len(answer),
                "details": details,
                "elapsed": item.get("elapsed_seconds"),
            }
        )
    prompt_total = len(task_rows)
    prompt_passed = sum(1 for row in task_rows if row["prompt_passed"])
    instruction_total = sum(row["instructions_total"] for row in task_rows)
    instruction_passed = sum(row["instructions_passed"] for row in task_rows)
    per_instruction = {
        name: {
            "passed": sum(1 for ok in values if ok),
            "total": len(values),
            "accuracy": round(sum(1 for ok in values if ok) / len(values), 4)
            if values
            else 0.0,
        }
        for name, values in sorted(instruction_counts.items())
    }
    return {
        "suite": "ifeval",
        "prompt_total": prompt_total,
        "prompt_passed": prompt_passed,
        "prompt_accuracy": round(prompt_passed / prompt_total, 4)
        if prompt_total
        else 0.0,
        "instruction_total": instruction_total,
        "instruction_passed": instruction_passed,
        "instruction_accuracy": round(instruction_passed / instruction_total, 4)
        if instruction_total
        else 0.0,
        "per_instruction": per_instruction,
        "rows": task_rows,
        "limit_instructions": limit_instructions,
        "note": "Deterministic heuristic scorer modelled on the IFEval specification.",
    }


FRAMES_JUDGE_SYSTEM = (
    "You are a strict factuality grader. You receive a question, the gold answer, and a model "
    "answer. Decide whether the model answer contains the correct answer semantically: accept "
    "equivalent phrasing, spelling variants, date formats, numbers with/without commas, and "
    "reordered names; reject missing, contradictory, or clearly different answers. Return only "
    'JSON: {"correct": true|false, "reason": "short"}'
)


def _normalize_frame_answer(value: str) -> str:
    text = value.lower().replace("’", "'").replace("–", "-").replace("—", "-")
    text = re.sub(r"[\"'`]", "", text)
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"[^a-z0-9а-яё\s.-]", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"^(the|a|an)\s+", "", text)
    return text.strip(" .-")


def frame_answer_matches(answer: str, gold: str) -> bool:
    norm_answer = _normalize_frame_answer(answer)
    norm_gold = _normalize_frame_answer(gold)
    if not norm_answer or not norm_gold:
        return False
    return norm_gold == norm_answer or norm_gold in norm_answer


async def _resolve_judge_credentials(api_base: str, api_key: str) -> tuple[str, str]:
    if api_base and api_key:
        return api_base, api_key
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


async def judge_frames_answer(
    client: httpx.AsyncClient,
    base: str,
    key: str,
    model: str,
    *,
    prompt: str,
    gold: str,
    answer: str,
) -> dict[str, Any]:
    payload = {
        "model": model,
        "temperature": 0,
        "max_tokens": 1500,
        "messages": [
            {"role": "system", "content": FRAMES_JUDGE_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"Question:\n{prompt}\n\nGold answer:\n{gold}\n\n"
                    f"Model answer:\n{answer[:12000]}\n\n"
                    'Ответь строго JSON: {"correct": true|false, "reason": "кратко"}'
                ),
            },
        ],
    }
    text = ""
    for _attempt in range(2):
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
        message = body["choices"][0]["message"]
        text = (
            message.get("content")
            or message.get("reasoning_content")
            or message.get("reasoning")
            or ""
        )
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            try:
                parsed = json.loads(text[start : end + 1])
                return {
                    "correct": bool(parsed.get("correct")),
                    "reason": str(parsed.get("reason") or ""),
                }
            except json.JSONDecodeError:
                pass
    return {"correct": False, "reason": "judge_no_json: " + text[:200]}


async def evaluate_frames_result(
    result: dict[str, Any],
    rows: list[dict[str, Any]],
    *,
    judge_model: str = DEFAULT_FRAMES_JUDGE,
    judge_repeats: int = 1,
    api_base: str = "",
    api_key: str = "",
    concurrency: int = 4,
) -> dict[str, Any]:
    by_index = {int(row["index"]): row for row in rows}
    base, key = await _resolve_judge_credentials(api_base, api_key)
    items = result.get("tasks") or []
    semaphore = asyncio.Semaphore(max(1, concurrency))

    async def grade(item: dict[str, Any]) -> dict[str, Any]:
        task_id = str(item.get("task_id") or "")
        match = re.fullmatch(r"frames_(\d+)", task_id)
        if not match:
            return {"task_id": task_id, "skipped": True}
        index = int(match.group(1))
        source = by_index.get(index)
        if source is None:
            return {"task_id": task_id, "skipped": True}
        answer = str(item.get("answer") or "")
        gold = str(source.get("answer") or "")
        deterministic = frame_answer_matches(answer, gold)
        votes: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=120.0) as client:
            for _ in range(max(1, judge_repeats)):
                async with semaphore:
                    try:
                        vote = await judge_frames_answer(
                            client,
                            base,
                            key,
                            judge_model,
                            prompt=str(source.get("prompt") or ""),
                            gold=gold,
                            answer=answer,
                        )
                    except Exception as exc:  # noqa: BLE001 - report judge failures per row
                        vote = {"correct": False, "reason": f"judge_error: {exc}"}
                votes.append(vote)
        correct = sum(1 for vote in votes if vote.get("correct")) > len(votes) / 2
        return {
            "task_id": task_id,
            "index": index,
            "correct": correct,
            "judge_correct_votes": sum(1 for vote in votes if vote.get("correct")),
            "judge_votes": len(votes),
            "deterministic_match": deterministic,
            "reason": votes[-1].get("reason") if votes else "",
            "reasoning_types": source.get("reasoning_types") or "",
            "elapsed_seconds": item.get("elapsed_seconds"),
            "answer_len": len(answer),
        }

    rows_out = await asyncio.gather(*(grade(item) for item in items))
    rows_out = [row for row in rows_out if not row.get("skipped")]
    total = len(rows_out)
    correct_count = sum(1 for row in rows_out if row["correct"])
    by_type: dict[str, list[bool]] = defaultdict(list)
    for row in rows_out:
        for label in [
            part.strip()
            for part in str(row["reasoning_types"]).split(",")
            if part.strip()
        ]:
            by_type[label].append(bool(row["correct"]))
    return {
        "suite": "frames",
        "judge_model": judge_model,
        "judge_repeats": judge_repeats,
        "total": total,
        "correct": correct_count,
        "accuracy": round(correct_count / total, 4) if total else 0.0,
        "deterministic_matches": sum(
            1 for row in rows_out if row["deterministic_match"]
        ),
        "by_reasoning_type": {
            label: {
                "correct": sum(1 for value in values if value),
                "total": len(values),
                "accuracy": round(sum(1 for value in values if value) / len(values), 4),
            }
            for label, values in sorted(by_type.items())
        },
        "rows": rows_out,
    }


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("prepare-ifeval", "prepare-frames"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--out", type=Path, required=True)
        cmd.add_argument("--limit", type=int, default=0)
        cmd.add_argument("--seed", type=int, default=42)
        cmd.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)

    if_eval = sub.add_parser("evaluate-ifeval")
    if_eval.add_argument("--result", type=Path, required=True)
    if_eval.add_argument("--json-out", type=Path, default=None)
    if_eval.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)

    f_eval = sub.add_parser("evaluate-frames")
    f_eval.add_argument("--result", type=Path, required=True)
    f_eval.add_argument("--json-out", type=Path, default=None)
    f_eval.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    f_eval.add_argument("--judge-model", default=DEFAULT_FRAMES_JUDGE)
    f_eval.add_argument("--judge-repeats", type=int, default=1)
    f_eval.add_argument("--api-base", default="")
    f_eval.add_argument("--api-key", default="")
    f_eval.add_argument("--concurrency", type=int, default=4)

    args = parser.parse_args()
    if args.command == "prepare-ifeval":
        rows = load_ifeval(args.cache_dir)
        tasks = build_ifeval_tasks(rows, limit=args.limit, seed=args.seed)
        _write_json(args.out, tasks)
        print(f"wrote {len(tasks)} IFEval tasks to {args.out}")
        return 0
    if args.command == "prepare-frames":
        rows = load_frames(args.cache_dir)
        tasks = build_frames_tasks(rows, limit=args.limit, seed=args.seed)
        _write_json(args.out, tasks)
        print(f"wrote {len(tasks)} FRAMES tasks to {args.out}")
        return 0
    if args.command == "evaluate-ifeval":
        result = json.loads(args.result.read_text(encoding="utf-8"))
        report = evaluate_ifeval_result(result, load_ifeval(args.cache_dir))
        if args.json_out:
            _write_json(args.json_out, report)
        print(
            f"IFEval prompts {report['prompt_passed']}/{report['prompt_total']} "
            f"({report['prompt_accuracy'] * 100:.1f}%), instructions "
            f"{report['instruction_passed']}/{report['instruction_total']} "
            f"({report['instruction_accuracy'] * 100:.1f}%)"
        )
        for row in report["rows"]:
            if not row["prompt_passed"]:
                failed = [d["instruction"] for d in row["details"] if not d["passed"]]
                print(f"  {row['task_id']}: failed {', '.join(failed)}")
        return 0
    if args.command == "evaluate-frames":
        result = json.loads(args.result.read_text(encoding="utf-8"))
        report = asyncio.run(
            evaluate_frames_result(
                result,
                load_frames(args.cache_dir),
                judge_model=args.judge_model,
                judge_repeats=args.judge_repeats,
                api_base=args.api_base,
                api_key=args.api_key,
                concurrency=args.concurrency,
            )
        )
        if args.json_out:
            _write_json(args.json_out, report)
        print(
            f"FRAMES {report['correct']}/{report['total']} "
            f"({report['accuracy'] * 100:.1f}%), judge={report['judge_model']}, "
            f"deterministic_matches={report['deterministic_matches']}"
        )
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
