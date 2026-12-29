"""Tests for the ready-made public benchmarks adapter (IFEval + FRAMES)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
MODULE_PATH = HERE.parents[2] / "scripts" / "eval" / "public_suites.py"


def _load_module():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("synchro_public_suites", MODULE_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


suites = _load_module()


def _check(instruction: str, kwargs: dict[str, Any], answer: str, prompt: str = "") -> bool:
    return suites.check_ifeval_instruction(instruction, kwargs, answer, prompt)


def test_ifeval_basic_constraints() -> None:
    assert _check("punctuation:no_comma", {}, "Без запятых и точек.")
    assert not _check("punctuation:no_comma", {}, "Запятая, есть.")
    assert _check("change_case:english_capital", {}, "ALL WORDS ARE UPPERCASE")
    assert not _check("change_case:english_capital", {}, "Mixed Case")
    assert _check("change_case:english_lowercase", {}, "all words are lowercase")
    assert _check(
        "length_constraints:number_words",
        {"relation": "at least", "num_words": 5},
        "one two three four five six",
    )
    assert not _check(
        "length_constraints:number_words",
        {"relation": "less than", "num_words": 5},
        "one two three four five six",
    )


def test_ifeval_keywords_and_formats() -> None:
    assert _check("keywords:existence", {"keywords": ["alpha", "beta"]}, "Alpha and BETA")
    assert not _check("keywords:existence", {"keywords": ["alpha", "gamma"]}, "Alpha and beta")
    assert _check("keywords:forbidden_words", {"forbidden_words": ["sad"]}, "This is a glad day.")
    assert not _check("keywords:forbidden_words", {"forbidden_words": ["sad"]}, "This is sad.")
    assert _check(
        "keywords:frequency",
        {"keyword": "war", "frequency": 2, "relation": "at least"},
        "war and War",
    )
    assert _check(
        "keywords:letter_frequency",
        {"letter": "q", "let_frequency": 1, "let_relation": "less than"},
        "abc",
    )
    assert _check("detectable_format:title", {}, "<<My title>>\nBody")
    assert _check("startend:quotation", {}, '"quoted text"')
    assert not _check("startend:quotation", {}, "quoted text")
    assert _check("detectable_format:json_format", {}, '```json\n{"a": 1}\n```')
    assert not _check("detectable_format:json_format", {}, "not json")
    assert _check("detectable_format:constrained_response", {}, "My answer is yes.")


def test_ifeval_lists_sections_placeholders_postscript_and_multi() -> None:
    assert _check(
        "detectable_format:number_bullet_lists",
        {"num_bullets": 2},
        "* first\n* second",
        "exactly 2 bullet points",
    )
    assert _check(
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 2},
        "*one* and *two*",
        "at least 2 highlighted sections",
    )
    assert _check(
        "detectable_format:number_highlighted_sections",
        {"num_highlights": 1},
        "*italic text*",
        "Include one italic text section. Make your entire response less than 30 words.",
    )
    assert _check(
        "detectable_content:number_placeholders",
        {"num_placeholders": 2},
        "[name] and [address]",
        "at least 2 placeholders",
    )
    assert _check(
        "detectable_format:multiple_sections",
        {"section_spliter": "SECTION", "num_sections": 2},
        "SECTION 1\nA\nSECTION 2\nB",
    )
    assert _check("detectable_content:postscript", {"postscript_marker": "P.S."}, "Body. P.S. Bye.")
    assert _check(
        "combination:repeat_prompt",
        {"prompt_to_repeat": "Repeat me"},
        "Repeat me\nAnswer follows",
    )
    assert _check("combination:two_responses", {}, "First answer.\n******\nSecond answer.")
    assert not _check("combination:two_responses", {}, "Only one answer.")
    assert _check(
        "startend:end_checker",
        {"end_phrase": "The end."},
        "Story... The end.",
    )


def test_ifeval_paragraphs_and_language() -> None:
    assert _check(
        "length_constraints:number_paragraphs",
        {"num_paragraphs": 2},
        "First paragraph\n***\nSecond paragraph",
        "exactly 2 paragraphs",
    )
    assert _check(
        "length_constraints:nth_paragraph_first_word",
        {"num_paragraphs": 2, "nth_paragraph": 2, "first_word": "weekend"},
        "First paragraph\n\nWeekend is here.",
        "2 paragraphs",
    )
    assert _check("language:response_language", {"language": "ru"}, "Привет, это тест.")
    assert _check(
        "language:response_language", {"language": "de"}, "Das ist gut und nicht schlecht."
    )
    assert not _check("language:response_language", {"language": "de"}, "This is English only.")


def test_frames_answer_normalization_and_matching() -> None:
    assert suites.frame_answer_matches("The answer is Jane Ballou.", "Jane Ballou")
    assert suites.frame_answer_matches("506,000", "506000")
    assert suites.frame_answer_matches("It is 87 years.", "87")
    assert not suites.frame_answer_matches("I do not know.", "Jane Ballou")


def test_frames_judge_uses_reasoning_when_content_empty() -> None:
    import asyncio

    class _Response:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "reasoning": '{"correct": true, "reason": "ok"}',
                        }
                    }
                ]
            }

    class _Client:
        async def post(self, *args, **kwargs) -> _Response:  # noqa: ANN002, ANN003
            return _Response()

    result = asyncio.run(
        suites.judge_frames_answer(
            _Client(), "http://judge", "key", "model", prompt="q", gold="21", answer="21"
        )
    )
    assert result == {"correct": True, "reason": "ok"}


def test_ifeval_report_aggregates_prompt_and_instruction_scores() -> None:
    rows = [
        {
            "key": 1,
            "prompt": "Say hi without commas",
            "instruction_id_list": ["punctuation:no_comma", "keywords:existence"],
            "kwargs": [{}, {"keywords": ["hi"]}],
        }
    ]
    result = {"tasks": [{"task_id": "ifeval_1", "answer": "hi there"}]}
    report = suites.evaluate_ifeval_result(result, rows)
    assert report["prompt_total"] == 1
    assert report["prompt_passed"] == 1
    assert report["instruction_passed"] == 2
    assert report["per_instruction"]["punctuation:no_comma"]["accuracy"] == 1.0
