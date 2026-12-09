from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest
from openhands.sdk import LLM
from openhands.sdk.launch.resolve import LaunchStores, resolve
from openhands.sdk.mcp.config import MCPServer
from openhands.sdk.plugin import Plugin
from openhands.sdk.profiles.agent_profile import OpenHandsAgentProfile
from openhands.sdk.settings.model import OpenHandsAgentSettings

PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "ux"
HOOK = PLUGIN / "hooks" / "scripts" / "ensure_agent_profiles.py"


@pytest.mark.parametrize("legacy", [False, True])
def test_role_profile_resolves_before_plugin_mcp_is_attached(tmp_path: Path, legacy: bool) -> None:
    path = tmp_path / ".openhands" / "agent-profiles" / "vibebb-ux.json"
    if legacy:
        path.parent.mkdir(parents=True)
        path.write_text(
            json.dumps(
                {
                    "schema_version": 3,
                    "id": "19cda891-7dff-4e46-8e35-ad30b2f76cc6",
                    "name": "vibebb-ux",
                    "revision": 4,
                    "agent_kind": "openhands",
                    "llm_profile_ref": "custom-model",
                    "mcp_server_refs": ["ux", "custom-tools"],
                    "secret_refs": [],
                    "system_message_suffix": "Custom suffix",
                }
            ),
            encoding="utf-8",
        )
    result = subprocess.run(
        [sys.executable, str(HOOK)],
        env={**os.environ, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
    )
    finding = json.loads(result.stdout)
    assert finding["provisioned"] is not legacy
    assert finding["migrated"] is legacy
    profile = OpenHandsAgentProfile.model_validate_json(path.read_text(encoding="utf-8"))
    assert profile.condenser.model_dump()["max_tokens"] == 140_000
    assert profile.condenser.model_dump()["max_size"] == 60
    assert profile.mcp_server_refs == (["custom-tools"] if legacy else [])
    if legacy:
        assert str(profile.id) == "19cda891-7dff-4e46-8e35-ad30b2f76cc6"
        assert profile.revision == 4
        assert profile.llm_profile_ref == "custom-model"
        assert profile.system_message_suffix == "Custom suffix"

    stores = LaunchStores(
        llm_profiles=Mock(load=Mock(return_value=LLM(model="openai/test"))),
        mcp_config={"custom-tools": MCPServer(command="custom-mcp")},
        skills=list,
    )
    settings = resolve(profile, stores).settings
    assert isinstance(settings, OpenHandsAgentSettings)
    assert set(settings.mcp_config) == ({"custom-tools"} if legacy else set())
    assert set(Plugin.load(PLUGIN).add_mcp_config_to(settings.mcp_config)) == (
        {"ux", "custom-tools"} if legacy else {"ux"}
    )
