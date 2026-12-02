from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from mcp import types

from ux_creator import mcp_server
from ux_creator.sisters import SISTERS


async def _call_tool(name: str, arguments: dict[str, Any]) -> object:
    return await mcp_server.call_tool(
        None, mcp_server.types.CallToolRequestParams(name=name, arguments=arguments)
    )


def _payload(result: types.CallToolResult) -> dict[str, Any]:
    assert result.content and isinstance(result.content[0], types.TextContent)
    return json.loads(result.content[0].text)


def _dispatch_payload(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    result = asyncio.run(mcp_server.dispatch_tool(name, arguments))
    assert isinstance(result, dict)
    return result


def test_unknown_tool_is_a_transport_error() -> None:
    result = asyncio.run(_call_tool("ux_unknown", {}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    assert _payload(result) == {"verdict": "fail", "detail": "unknown tool ux_unknown"}


def test_handler_exception_is_a_typed_transport_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(_name: str, _arguments: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("handler failed")

    monkeypatch.setattr(mcp_server, "dispatch_tool", fail)
    result = asyncio.run(_call_tool("ux_doctor", {}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    payload = _payload(result)
    assert payload["detail"] == "ux_doctor error: handler failed"
    assert payload["error_type"] == "RuntimeError"


def test_missing_required_argument_is_a_validation_error() -> None:
    result = asyncio.run(_call_tool("ux_render", {}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    content = result.content
    assert content and isinstance(content[0], types.TextContent)
    assert "Input validation error" in content[0].text
    assert "'dir'" in content[0].text


def test_extra_property_is_a_validation_error() -> None:
    result = asyncio.run(_call_tool("ux_doctor", {"unexpected": "value"}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    content = result.content
    assert content and isinstance(content[0], types.TextContent)
    assert "Input validation error" in content[0].text


def test_wrong_argument_type_is_a_validation_error(tmp_path: Path) -> None:
    result = asyncio.run(_call_tool("ux_render", {"workspace": str(tmp_path), "dir": 42}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    content = result.content
    assert content and isinstance(content[0], types.TextContent)
    assert "Input validation error" in content[0].text
    assert "'dir'" in content[0].text


def test_gate_validation_failure_is_not_a_transport_error() -> None:
    result = asyncio.run(_call_tool("ux_validate_contract", {"contract": {}}))
    assert isinstance(result, types.CallToolResult)
    content = result.content
    assert content and isinstance(content[0], types.TextContent)
    payload = json.loads(content[0].text)
    assert payload["verdict"] == "fail"
    assert payload["stage"] == "validate"


def test_path_escape_is_a_transport_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    result = asyncio.run(_call_tool("ux_render", {"workspace": str(tmp_path), "dir": "../outside"}))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error is True
    payload = _payload(result)
    assert payload["error_type"] == "ValueError"
    assert "outside the workspace" in payload["detail"]


def test_ux_render_checks_only_its_sources_and_destinations(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    diagrams = tmp_path / "diagrams"
    diagrams.mkdir()
    (diagrams / "unrelated").symlink_to(tmp_path, target_is_directory=True)
    arguments = {"workspace": str(tmp_path), "dir": "diagrams"}
    safe = asyncio.run(_call_tool("ux_render", arguments))
    assert isinstance(safe, types.CallToolResult)
    assert not safe.is_error

    def unexpected_render(*_args: object, **_kwargs: object) -> None:
        pytest.fail("no renderer should run before all paths are validated")

    monkeypatch.setattr("ux_creator.render.render_mermaid", unexpected_render)
    (diagrams / "earlier.mmd").write_text("flowchart TD", encoding="utf-8")
    (diagrams / "flow.mmd").write_text("flowchart TD", encoding="utf-8")
    (diagrams / "flow.svg").symlink_to(tmp_path / "outside.svg")
    result = asyncio.run(_call_tool("ux_render", arguments))
    assert isinstance(result, types.CallToolResult)
    assert result.is_error
    assert "symlink" in _payload(result)["detail"]


def test_record_tools_are_declared_append_only() -> None:
    tools = {tool.name: tool for tool in mcp_server.tool_specs()}
    append_tools = {
        "ux_record_decision",
        "ux_record_impression",
        "ux_record_vision_review",
    }
    assert append_tools | {"ux_records_status"} <= tools.keys()
    for name in append_tools:
        annotations = tools[name].annotations
        assert annotations is not None
        assert annotations.read_only_hint is False
        assert annotations.destructive_hint is False
        assert annotations.idempotent_hint is False
    status_annotations = tools["ux_records_status"].annotations
    assert status_annotations is not None
    assert status_annotations.read_only_hint is True
    delegate_annotations = tools["ux_delegate"].annotations
    assert delegate_annotations is not None
    assert delegate_annotations.read_only_hint is True
    assert delegate_annotations.destructive_hint is False
    render_annotations = tools["ux_render"].annotations
    assert render_annotations is not None
    assert render_annotations.read_only_hint is False
    assert render_annotations.destructive_hint is False
    assert render_annotations.idempotent_hint is True


def test_mcp_tools_have_explicit_descriptions() -> None:
    for tool in mcp_server.tool_specs():
        assert tool.description
        assert tool.description.strip() != tool.name.replace("_", " ")


@pytest.mark.parametrize("linked_request_target", [False, True])
def test_mcp_request_and_delegate_round_trip(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, linked_request_target: bool
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    contract_path = tmp_path / "smart-kettle.ux.json"
    contract_path.write_bytes(
        (
            Path(__file__).resolve().parents[1] / "examples/smart-kettle/smart-kettle.ux.json"
        ).read_bytes()
    )
    if linked_request_target:
        liaison_dir = tmp_path / "liaison"
        liaison_dir.mkdir()
        (liaison_dir / "circuit-request.ux-request.json").symlink_to(
            tmp_path.parent / "outside-request.json"
        )
    request = _dispatch_payload(
        "ux_request",
        {
            "contract_path": str(contract_path),
            "id": "circuit-request",
            "target_agent": "circuit",
            "stage": "design",
            "risk": "high",
            "purpose": "Coordinate the status LED hardware change",
            "rationale": "job boil requires a readable status LED",
            "requested_changes": ["review the status LED driver"],
            "expected_deliverables": ["updated circuit design"],
            "acceptance": ["status remains visible during keep warm"],
            "workspace": str(tmp_path),
            "liaison_dir": "liaison",
        },
    )
    if linked_request_target:
        assert request["verdict"] == "fail"
        assert "symlink" in request["detail"]
        assert (tmp_path / "liaison/circuit-request.ux-request.json").is_symlink()
        assert not (tmp_path.parent / "outside-request.json").exists()
        return
    assert request["verdict"] == "pass"
    delegated = _dispatch_payload(
        "ux_delegate",
        {
            "request_id": "circuit-request",
            "workspace": str(tmp_path),
            "liaison_dir": "liaison",
        },
    )
    assert delegated["verdict"] == "pass"
    assert delegated["delegate"]["subagent_type"] == SISTERS["circuit"].liaison_agent
    assert "task_tool_set" not in delegated["delegate"]
    assert SISTERS["circuit"].record_decision_tool in delegated["delegate"]["prompt"]
    assert SISTERS["circuit"].record_impression_tool in delegated["delegate"]["prompt"]
    assert "ux_record_" not in delegated["delegate"]["prompt"]


def test_records_status_mcp_tool_uses_current_workspace(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "selected"
    selected.mkdir()
    with pytest.raises(ValueError, match="workspace must be the absolute path"):
        _dispatch_payload("ux_records_status", {})
    payload = _dispatch_payload("ux_records_status", {"workspace": str(selected)})
    assert payload["records_dir"] == str(selected / "observations" / "ux")


@pytest.mark.parametrize(
    ("tool", "file_arg", "filename", "output"),
    [
        ("ux_propose", "proposals_path", "kettle.ux-proposals.json", "kettle.triage.json"),
        ("ux_produce", "plan_path", "kettle.production.json", "kettle.production-status.json"),
    ],
)
def test_mcp_rejects_symlinked_generated_output(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tool: str,
    file_arg: str,
    filename: str,
    output: str,
) -> None:
    monkeypatch.setenv("OPENHANDS_PROJECT_DIR", str(tmp_path))
    selected = tmp_path / "selected"
    out = selected / "out"
    out.mkdir(parents=True)
    example = Path(__file__).resolve().parents[1] / "examples/smart-kettle"
    for key, source in {
        "kettle.ux.json": "smart-kettle.ux.json",
        "kettle.ux-proposals.json": "smart-kettle.ux-proposals.json",
    }.items():
        (selected / key).write_bytes((example / source).read_bytes())
    outside = tmp_path / output
    (out / output).symlink_to(outside)
    args = {"workspace": str(selected), "out_dir": "out", file_arg: filename}
    if tool == "ux_propose":
        args["contract_path"] = "kettle.ux.json"
    result = _dispatch_payload(tool, args)
    assert result["verdict"] == "fail"
    assert "symlink" in result["detail"]
    assert not outside.exists()


def test_writers_require_selected_workspace() -> None:
    for name, paths in (
        ("ux_from_ruby", {"source": "in.ux.rb", "out": "out.ux.json"}),
        ("ux_import", {"contract_path": "in.ux.json", "system": "fw", "file": "source.json"}),
        ("ux_render", {"dir": "."}),
    ):
        result = asyncio.run(_call_tool(name, paths))
        assert isinstance(result, types.CallToolResult)
        assert result.is_error is True
        content = result.content[0]
        assert isinstance(content, types.TextContent)
        assert "'workspace'" in content.text
