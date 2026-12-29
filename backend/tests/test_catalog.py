from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.catalog import loader

KEY_PATTERN = re.compile(r"^[a-z0-9_]{1,64}$")
ALLOWED_TIERS = {"reasoning", "code", "fast", "analysis"}


def test_catalog_loads_expected_counts() -> None:
    presets = loader.load_presets()
    agents = loader.load_agents()

    assert len(presets) == 12
    assert len(agents) == 16


def test_keys_are_unique_and_valid() -> None:
    presets = loader.load_presets()
    agents = loader.load_agents()

    preset_keys = [item.key for item in presets]
    agent_keys = [item.key for item in agents]
    assert len(preset_keys) == len(set(preset_keys))
    assert len(agent_keys) == len(set(agent_keys))
    assert all(KEY_PATTERN.match(key) for key in preset_keys)
    assert all(KEY_PATTERN.match(key) for key in agent_keys)


def test_agents_have_required_content() -> None:
    for agent in loader.load_agents():
        assert agent.name.strip()
        assert agent.description.strip()
        assert agent.system_prompt.strip()
        assert agent.model_tier in ALLOWED_TIERS
        assert isinstance(agent.skills, tuple)


def test_presets_have_required_content_and_existing_agents() -> None:
    agent_keys = {item.key for item in loader.load_agents()}
    for preset in loader.load_presets():
        assert preset.name.strip()
        assert preset.description.strip()
        assert preset.instructions.strip()
        assert preset.default_agent_keys
        assert all(key in agent_keys for key in preset.default_agent_keys)
        # Idea 2.1: every role preset lists typical tasks for the catalog page.
        assert preset.sample_tasks
        assert all(task.strip() for task in preset.sample_tasks)


def test_system_prompt_prefers_inline_tables_and_charts() -> None:
    preset = loader.get_preset("documents")
    agent = loader.get_agent("documentalist")
    assert preset is not None and agent is not None
    prompt = loader.build_system_prompt(preset, agent)
    assert "Markdown-таблиц" in prompt
    assert "create_chart" in prompt


def test_researcher_prompt_demands_concise_output_and_no_plan_skill() -> None:
    agent = loader.get_agent("researcher")
    assert agent is not None
    assert "методологических преамбул" in agent.system_prompt
    assert "update_plan" not in agent.skills


def test_lookup_helpers() -> None:
    preset = loader.get_preset("software_development")
    assert preset is not None
    assert preset.name == "Разработка ПО"

    agents = loader.get_preset_agents(preset)
    assert [item.key for item in agents] == list(preset.default_agent_keys)

    assert loader.get_agent("developer") is not None
    assert loader.get_agent("missing") is None
    assert loader.get_preset("missing") is None


def test_invalid_catalog_raises_runtime_error(tmp_path: Path, monkeypatch) -> None:
    bad_catalog = tmp_path / "presets.yaml"
    bad_catalog.write_text(
        "- key: broken\n"
        "  name: Broken\n"
        "  description: Broken preset\n"
        "  instructions: Do things\n"
        "  default_agent_keys: [does_not_exist]\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(loader, "PRESETS_PATH", bad_catalog)
    loader.load_presets.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="unknown agent"):
            loader.load_presets()
    finally:
        loader.load_presets.cache_clear()


def test_required_field_is_enforced(tmp_path: Path, monkeypatch) -> None:
    bad_catalog = tmp_path / "agents.yaml"
    bad_catalog.write_text(
        "- key: empty\n  name: Empty\n  description: Empty\n  system_prompt: '   '\n"
        "  model_tier: fast\n  skills: []\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(loader, "AGENTS_PATH", bad_catalog)
    loader.load_agents.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="system_prompt"):
            loader.load_agents()
    finally:
        loader.load_agents.cache_clear()
