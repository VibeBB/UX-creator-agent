"""Sibling import adapters and ux-request writer tests."""

from __future__ import annotations

import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import pytest
from pydantic import ValidationError

from ux_creator import requests
from ux_creator.contract import UXContract
from ux_creator.imports import extract_touchpoints, import_source
from ux_creator.requests import (
    TARGET_AGENTS,
    UXRequest,
    build_request,
    load_request,
    write_request,
    write_sister_requests,
)

NOW = datetime(2025, 1, 1, tzinfo=UTC)


def _build(
    contract: UXContract,
    workspace: Path,
    *,
    request_id: str = "request-one",
    target_agent: str = "mech",
    risk: Literal["low", "high"] = "low",
    purpose: str = "Improve the enclosure interaction",
    rationale: str = "A lower edge makes the button easier to locate.",
    inputs: list[str] | None = None,
    depends_on: list[str] | None = None,
) -> UXRequest:
    return build_request(
        contract,
        id=request_id,
        target_agent=target_agent,
        stage="design",
        risk=risk,
        purpose=purpose,
        rationale=rationale,
        requested_changes=["raise the button"],
        inputs=inputs or [],
        expected_deliverables=["updated enclosure"],
        acceptance=["button can be found by touch"],
        depends_on=depends_on or [],
        workspace=workspace,
        now=NOW,
    )


def test_circuit_extract() -> None:
    data = {
        "system": "circuit",
        "connectors": [
            {"ref": "J1", "housing": "USB-C", "cavities": ["1", "2"]},
            {"ref": "SW1"},
        ],
    }
    assert extract_touchpoints("circuit", data) == ["J1", "SW1", "USB-C"]


def test_mech_extract() -> None:
    data = {
        "system": "mech",
        "anchors": [{"name": "clip_a", "kind": "clip"}, {"name": "grommet_b"}],
    }
    assert extract_touchpoints("mech", data) == ["clip_a", "grommet_b"]


def test_wire_extract() -> None:
    data = {"connectors": [{"id": "C1"}, {"id": "C2"}]}
    assert extract_touchpoints("wire", data) == ["C1", "C2"]


def test_import_records_provenance(contract_dict: dict[str, Any], tmp_path: Path) -> None:
    src = tmp_path / "board.connectivity.json"
    src.write_text(
        json.dumps({"system": "circuit", "connectors": [{"ref": "J1"}]}), encoding="utf-8"
    )
    contract = import_source(UXContract.model_validate(contract_dict), "circuit", src)
    assert contract.imports[0].system == "circuit"
    assert contract.imports[0].extracted == ["J1"]
    assert len(contract.imports[0].sha256) == 64


def test_import_rejects_wrong_system(contract_dict: dict[str, Any], tmp_path: Path) -> None:
    src = tmp_path / "x.envelope.json"
    src.write_text(json.dumps({"system": "mech", "anchors": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="declares system"):
        import_source(UXContract.model_validate(contract_dict), "circuit", src)


def test_request_low_risk(contract_dict: dict[str, Any], tmp_path: Path) -> None:
    contract = UXContract.model_validate(contract_dict)
    req = _build(contract, tmp_path)
    path = write_request(req, tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema_version"] == 2
    assert data["system"] == "ux-creator"
    assert data["risk"] == "low"
    assert data["created_at"] == NOW.isoformat()
    assert load_request(path) == req


def test_request_high_risk_needs_job_id(contract_dict: dict[str, Any]) -> None:
    contract = UXContract.model_validate(contract_dict)
    with pytest.raises(ValueError, match="job id"):
        _build(
            contract,
            Path("."),
            target_agent="circuit",
            risk="high",
            rationale="just because",
        )


@pytest.mark.parametrize("rationale", ["", " \t\n"])
def test_low_risk_default_rationale_is_usable_by_sisters(
    contract_dict: dict[str, Any], tmp_path: Path, rationale: str
) -> None:
    request = _build(UXContract.model_validate(contract_dict), tmp_path, rationale=rationale)
    path = write_request(request, tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["rationale"] == request.purpose
    assert load_request(path) == request


def test_legacy_blank_rationale_remains_readable(
    contract_dict: dict[str, Any], tmp_path: Path
) -> None:
    request = _build(UXContract.model_validate(contract_dict), tmp_path)
    payload = request.model_dump()
    payload["rationale"] = ""
    path = tmp_path / f"{request.id}.ux-request.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    assert load_request(path).rationale == ""


def test_high_risk_blank_rationale_cannot_fall_back_to_purpose(
    contract_dict: dict[str, Any], tmp_path: Path
) -> None:
    with pytest.raises(ValueError, match="job id"):
        _build(
            UXContract.model_validate(contract_dict),
            tmp_path,
            risk="high",
            purpose="job j1 needs a quieter circuit driver",
            rationale="",
        )


def test_request_high_risk_with_job_id(contract_dict: dict[str, Any]) -> None:
    contract = UXContract.model_validate(contract_dict)
    req = _build(
        contract,
        Path("."),
        target_agent="circuit",
        risk="high",
        rationale="job j1 requires a quieter pump driver",
    )
    assert req.target_agent == "circuit"


def test_request_unknown_target(contract_dict: dict[str, Any]) -> None:
    contract = UXContract.model_validate(contract_dict)
    with pytest.raises(ValueError, match="target_agent"):
        _build(contract, Path("."), target_agent="nobody")


def test_target_agents() -> None:
    assert set(TARGET_AGENTS) == {
        "bard",
        "circuit",
        "dashboard",
        "doc",
        "firmware",
        "fpga",
        "mech",
        "prodeng",
        "sim",
        "wire",
    }


def test_request_hashes_workspace_inputs(contract_dict: dict[str, Any], tmp_path: Path) -> None:
    contract = UXContract.model_validate(contract_dict)
    source = tmp_path / "input.json"
    source.write_text('{"revision":1}\n', encoding="utf-8")
    request = _build(contract, tmp_path, inputs=["input.json"])
    assert request.inputs[0].path == "input.json"
    assert len(request.inputs[0].sha256) == 64
    for value in ("../outside.json", str(source.resolve()), "missing.json"):
        with pytest.raises(ValueError, match=r"workspace-relative|outside|does not exist"):
            _build(contract, tmp_path, inputs=[value])


def test_request_rejects_short_purpose_and_naive_timestamp(
    contract_dict: dict[str, Any], tmp_path: Path
) -> None:
    contract = UXContract.model_validate(contract_dict)
    request = _build(contract, tmp_path)
    payload = request.model_dump()
    payload["purpose"] = "short"
    with pytest.raises(ValidationError, match="purpose"):
        UXRequest.model_validate(payload)
    payload = request.model_dump()
    payload["created_at"] = "2025-01-01T00:00:00"
    with pytest.raises(ValidationError, match="timezone"):
        UXRequest.model_validate(payload)


@pytest.mark.parametrize(
    "dependencies",
    [["request-one"], ["other", "other"]],
)
def test_request_rejects_self_and_duplicate_dependencies(
    contract_dict: dict[str, Any], tmp_path: Path, dependencies: list[str]
) -> None:
    contract = UXContract.model_validate(contract_dict)
    request = _build(contract, tmp_path)
    payload = request.model_dump()
    payload["depends_on"] = dependencies
    with pytest.raises(ValidationError, match="depends_on"):
        UXRequest.model_validate(payload)


def test_request_writer_refuses_different_overwrite(
    contract_dict: dict[str, Any], tmp_path: Path
) -> None:
    contract = UXContract.model_validate(contract_dict)
    first = _build(contract, tmp_path)
    path = write_request(first, tmp_path)
    assert write_request(first, tmp_path) == path
    second = _build(contract, tmp_path, purpose="A different enclosure request")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        write_request(second, tmp_path)
    assert write_request(second, tmp_path, replace=True) == path
    assert load_request(path) == second


def test_request_writer_does_not_publish_incomplete_file(
    contract_dict: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = _build(UXContract.model_validate(contract_dict), tmp_path)
    liaison = tmp_path / "liaison"

    def interrupted(_fd: int) -> None:
        raise OSError("interrupted write")

    with monkeypatch.context() as patch:
        patch.setattr(requests.os, "fsync", interrupted)
        with pytest.raises(OSError, match="interrupted write"):
            write_request(request, liaison)
        assert list(liaison.iterdir()) == []
    assert load_request(write_request(request, liaison)) == request


@pytest.mark.parametrize(("umask", "mode"), [(0o022, 0o644), (0o077, 0o600)])
def test_request_writer_preserves_umask(
    contract_dict: dict[str, Any], tmp_path: Path, umask: int, mode: int
) -> None:
    request = _build(UXContract.model_validate(contract_dict), tmp_path)
    previous = os.umask(umask)
    try:
        path = write_request(request, tmp_path / "liaison")
    finally:
        os.umask(previous)
    assert stat.S_IMODE(path.stat().st_mode) == mode


def test_request_batch_validates_all_sisters_before_writing_and_resumes(
    contract_dict: dict[str, Any], tmp_path: Path
) -> None:
    contract = UXContract.model_validate(contract_dict)
    liaison = tmp_path / "liaison"
    drafts = [
        {
            "id": f"design-{target}",
            "target_agent": target,
            "stage": "design",
            "risk": "low",
            "purpose": "Check the workspace design handoff",
            "requested_changes": ["Review the interface"],
            "expected_deliverables": ["Interface review"],
            "acceptance": ["Record the findings"],
        }
        for target in TARGET_AGENTS
    ]
    with pytest.raises(ValueError, match="exactly one request"):
        write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts[:9]))
    last = drafts[-1]
    last["risk"] = "high"
    with pytest.raises(ValueError, match="wire: high-risk requests must cite"):
        write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts))
    assert not liaison.exists()
    last["risk"] = "low"
    liaison.mkdir()
    for input_path in ("liaison", "."):
        last["inputs"] = [input_path]
        with pytest.raises(ValueError, match="input contains the batch output directory"):
            write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts))
        assert not list(liaison.iterdir())
    last.pop("inputs")
    paths = write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts))
    assert set(paths) == set(TARGET_AGENTS)
    assert all(load_request(path).target_agent == target for target, path in paths.items())
    original = paths["bard"].read_bytes()
    paths["wire"].unlink()
    assert write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts)) == paths
    assert paths["wire"].is_file()
    assert paths["bard"].read_bytes() == original
    last["purpose"] = "This is a different sister request"
    with pytest.raises(ValueError, match="refusing to overwrite"):
        write_sister_requests(contract, tmp_path, liaison, json.dumps(drafts))
