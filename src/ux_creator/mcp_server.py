"""Expose the ux_creator deterministic entry points over a stdio MCP transport.

Every tool returns a JSON text payload mirroring the CLI verdicts. The
transport never judges the design itself: observations carry no pass
authority beyond what the wrapped function returns.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from mcp import types
from mcp.server import Server, ServerRequestContext
from mcp.server.lowlevel import NotificationOptions
from mcp.server.models import InitializationOptions
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from . import __version__
from .advisory import (
    load_intake_records,
    load_visual_reviews,
    reconcile_findings,
    reconcile_intake,
)
from .contract import UXContract, load_contract
from .delegation import delegation_brief
from .doctor import run_doctor
from .gates import FAIL, PASS, run_gates
from .imports import import_source
from .production import load_plan, plan_sha256, run_production_gates, write_production
from .projections import write_projections, write_provenance
from .proposals import ProposalSet, triage, write_triage
from .records import (
    DecisionInput,
    InsightStatusInput,
    ReadInput,
    ReconcileInput,
    SongReceiptInput,
    StageImpressionInput,
    VisionReviewInput,
    record_decision,
    record_impression,
    record_insight,
    record_read,
    record_reconcile,
    record_song_receipt,
    record_vision_review,
    records_digest,
    records_search,
    records_summary,
)
from .render import ImageDetail, ImageIdentity, RenderResult, render_all, with_image_details
from .report import write_report
from .requests import build_request, load_request, write_request
from .responses import LiaisonStatus, UXResponse, liaison_status
from .review_checkpoint import ReviewCheckpointInput, review_checkpoint
from .ruby_bridge import contract_from_ruby, mruby_check
from .sisters import PRODUCT_STAGES, TARGET_AGENTS
from .vrp_hub import escalate as records_escalate
from .vrp_hub import hub as records_hub
from .work_checkpoint import WorkCheckpointInput, work_checkpoint
from .workspace import reject_symlinks, workspace_path

_SCHEMAS: dict[str, dict[str, Any]] = {
    "ux_review_checkpoint": ReviewCheckpointInput.model_json_schema(),
    "ux_work_checkpoint": WorkCheckpointInput.model_json_schema(),
    "ux_record_decision": DecisionInput.model_json_schema(),
    "ux_record_impression": StageImpressionInput.model_json_schema(),
    "ux_record_vision_review": VisionReviewInput.model_json_schema(),
    "ux_record_reconcile": ReconcileInput.model_json_schema(),
    "ux_record_insight": InsightStatusInput.model_json_schema(),
    "ux_record_song_receipt": SongReceiptInput.model_json_schema(),
    "ux_record_read": ReadInput.model_json_schema(),
    "ux_records_status": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "ux_records_digest": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "ux_records_hub": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "ux_records_escalate": {
        "type": "object",
        "properties": {},
        "additionalProperties": False,
    },
    "ux_records_search": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "system": {"type": "string"},
            "kind": {"type": "string", "enum": ["stage_impression", "vision_review"]},
            "stage": {"type": "string"},
            "artifact": {"type": "string", "description": "path fragment or sha256"},
            "severity": {"type": "string", "enum": ["info", "warning", "error"]},
            "open_only": {"type": "boolean"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200},
        },
        "additionalProperties": False,
    },
    "ux_doctor": {"type": "object", "properties": {}, "additionalProperties": False},
    "ux_validate_contract": {
        "type": "object",
        "properties": {"contract": {"type": "object"}},
        "required": ["contract"],
        "additionalProperties": False,
    },
    "ux_gates": {
        "type": "object",
        "properties": {"contract_path": {"type": "string"}, "workspace": {"type": "string"}},
        "required": ["contract_path"],
        "additionalProperties": False,
    },
    "ux_author": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
            "render": {"type": "boolean"},
            "workspace": {"type": "string"},
            "liaison_dir": {"type": "string"},
        },
        "required": ["contract_path", "out_dir"],
        "additionalProperties": False,
    },
    "ux_from_ruby": {
        "type": "object",
        "properties": {"source": {"type": "string"}, "out": {"type": "string"}},
        "required": ["source", "out"],
        "additionalProperties": False,
    },
    "ux_import": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "system": {"type": "string", "enum": ["circuit", "mech", "wire", "bard", "csv"]},
            "file": {"type": "string"},
        },
        "required": ["contract_path", "system", "file"],
        "additionalProperties": False,
    },
    "ux_request": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "id": {"type": "string"},
            "target_agent": {"type": "string", "enum": list(TARGET_AGENTS)},
            "stage": {"type": "string", "enum": list(PRODUCT_STAGES)},
            "risk": {"type": "string", "enum": ["low", "high"]},
            "purpose": {"type": "string"},
            "rationale": {"type": "string"},
            "requested_changes": {"type": "array", "items": {"type": "string"}},
            "inputs": {"type": "array", "items": {"type": "string"}},
            "expected_deliverables": {"type": "array", "items": {"type": "string"}},
            "acceptance": {"type": "array", "items": {"type": "string"}},
            "depends_on": {"type": "array", "items": {"type": "string"}},
            "workspace": {"type": "string"},
            "liaison_dir": {"type": "string"},
            "replace": {"type": "boolean"},
        },
        "required": [
            "contract_path",
            "id",
            "target_agent",
            "stage",
            "risk",
            "purpose",
            "requested_changes",
            "expected_deliverables",
            "acceptance",
        ],
        "additionalProperties": False,
    },
    "ux_delegate": {
        "type": "object",
        "properties": {
            "request_id": {"type": "string"},
            "workspace": {"type": "string"},
            "liaison_dir": {"type": "string"},
        },
        "required": ["request_id"],
        "additionalProperties": False,
    },
    "ux_propose": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "proposals_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path", "proposals_path", "out_dir"],
        "additionalProperties": False,
    },
    "ux_mruby_check": {
        "type": "object",
        "properties": {"source": {"type": "string"}},
        "required": ["source"],
        "additionalProperties": False,
    },
    "ux_review_reconcile": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
            "workspace": {"type": "string"},
        },
        "required": ["contract_path", "out_dir"],
        "additionalProperties": False,
    },
    "ux_produce": {
        "type": "object",
        "properties": {
            "plan_path": {"type": "string"},
            "out_dir": {"type": "string"},
            "workspace": {"type": "string"},
            "liaison_dir": {"type": "string"},
            "render": {"type": "boolean"},
        },
        "required": ["plan_path", "out_dir"],
        "additionalProperties": False,
    },
    "ux_liaison_status": {
        "type": "object",
        "properties": {
            "workspace": {"type": "string"},
            "liaison_dir": {"type": "string"},
            "attach_images": {"type": "boolean"},
            "image_details": {
                "type": "array",
                "items": ImageDetail.model_json_schema(),
                "maxItems": 32,
            },
        },
        "required": [],
        "additionalProperties": False,
    },
    "ux_change_check": {
        "type": "object",
        "properties": {
            "eco_path": {"type": "string"},
            "workspace": {"type": "string"},
        },
        "required": ["eco_path"],
        "additionalProperties": False,
    },
    "ux_intake_reconcile": {
        "type": "object",
        "properties": {
            "contract_path": {"type": "string"},
            "out_dir": {"type": "string"},
        },
        "required": ["contract_path", "out_dir"],
        "additionalProperties": False,
    },
    "ux_render": {
        "type": "object",
        "properties": {
            "dir": {"type": "string"},
            "image_details": {
                "type": "array",
                "items": ImageDetail.model_json_schema(),
                "maxItems": 32,
            },
        },
        "required": ["dir"],
        "additionalProperties": False,
    },
}

_DESCRIPTIONS = {
    "ux_work_checkpoint": (
        "Collect SHA-bound design, liaison and domain evidence with two fresh attempts per step "
        "and an immutable run budget. Coordinator only; executes no tasks and grants no acceptance."
    ),
    "ux_review_checkpoint": (
        "Persist bounded review collection checkpoints, revalidate SHA/session/delivery evidence, "
        "and issue one fresh native task brief. Coordinator only; never executes or resumes tasks."
    ),
    "ux_record_decision": "Append a validated, evidence-bound UX decision record.",
    "ux_record_impression": (
        "Record the impression that closes a stage: 400+ chars and 3+ sentences of prose, "
        "facets (observed, works, concerns with severity/about/anchor, maker and user "
        "feelings, next_actions), 2+ claims whose anchor is an exact token in the cited "
        "artifact, optional insights and an upstream entry (adopted/deferred/disputed/noted "
        "+ effect) for every sister impression you took in. Near copies fail."
    ),
    "ux_record_vision_review": (
        "Record what you thought after looking at an image: impression body (prose, facets, "
        "claims), findings and a lookback that re-checks every claim. reviewer is primary, "
        "blind (never shown the first review) or tiebreak."
    ),
    "ux_record_reconcile": (
        "Compare independent reviews of one image deterministically: [primary, blind] "
        "(round 1) or [primary, blind, tiebreak] (round 2, the last). A round-2 split is "
        "'unresolved' and counts as unknown."
    ),
    "ux_record_insight": (
        "Move an impression insight through tried / adopted / rejected / deferred / "
        "superseded. Adopted needs a deterministic gate pass and a decision; rejected "
        "insights need 'revisits' and new evidence before they return."
    ),
    "ux_record_song_receipt": (
        "Receive a bard song addressed to ux (liaison/<id>.bard-song.json). Songs never feed "
        "a gate, and a receipt never asks bard for another song."
    ),
    "ux_record_read": (
        "Record that you took in a sister artifact; resolves the impressions bound to its "
        "bytes. Answer each resolved ref in the upstream field of your next impression."
    ),
    "ux_records_status": "Summarize VRP record counts and the latest stop-hook verdict.",
    "ux_records_digest": (
        "Family-wide impression digest: integrity per plugin, open concerns, disputes, "
        "unanswered reads, insights, split vision reviews and undelivered songs."
    ),
    "ux_records_hub": (
        "UX hub view over every sister's impressions: per-sister concern, dispute, read, "
        "insight and review-split counts, plus concern cycles (A worries about B, B about "
        "A) that no single owner can close. Advisory; never a gate verdict."
    ),
    "ux_records_escalate": (
        "Drafts from every unresolved error-level sister concern: requested_changes for "
        "the next ux-request to the owning sister, or an ECR candidate when UX or the "
        "user owns it, each with the concern event ids as upstream. Advisory; writes "
        "nothing. production.error_concerns stays unknown until they are resolved."
    ),
    "ux_records_search": (
        "Search every plugin's impressions by keyword, plugin, stage, artifact or sha256, "
        "severity and open concerns. Broken logs are listed separately."
    ),
    "ux_doctor": "Check whether the local UX authoring environment is ready.",
    "ux_validate_contract": "Validate a UX contract against the strict contract schema.",
    "ux_gates": "Run deterministic UX contract gates in a workspace.",
    "ux_author": "Run contract gates and write UX projections and a report.",
    "ux_from_ruby": "Compile a UX Ruby DSL source file into contract JSON.",
    "ux_import": "Import a sibling artifact as provenance-bound UX touchpoints.",
    "ux_request": "Write a hash-bound SLP v2 request for a sister agent.",
    "ux_delegate": "Create the deterministic task-tool brief for a request.",
    "ux_propose": "Triage UX proposals and write eligible SLP v2 requests.",
    "ux_mruby_check": "Check Ruby source syntax with the pinned mruby tool.",
    "ux_review_reconcile": "Reconcile vision-review advisories with contract gates.",
    "ux_produce": "Run production-plan gates and write status projections.",
    "ux_liaison_status": "Reconcile SLP v2 requests, responses, dependencies, and artifacts.",
    "ux_change_check": "Check an ECO closes its ECR: pins, gate evidence, AI design review.",
    "ux_intake_reconcile": "Reconcile image-intake touchpoints against a UX contract.",
    "ux_render": "Render Mermaid and PlantUML sources under a workspace directory.",
}

_WRITE_TOOLS = {
    "ux_work_checkpoint",
    "ux_review_checkpoint",
    "ux_record_reconcile",
    "ux_record_insight",
    "ux_record_song_receipt",
    "ux_record_read",
    "ux_author",
    "ux_import",
    "ux_request",
    "ux_propose",
    "ux_from_ruby",
    "ux_produce",
    "ux_render",
    "ux_record_decision",
    "ux_record_impression",
    "ux_record_vision_review",
}
_APPEND_RECORD_TOOLS = {
    "ux_work_checkpoint",  # start reserves a finite attempt; never retry it automatically.
    "ux_review_checkpoint",  # start consumes a finite attempt; it is not idempotent.
    "ux_record_reconcile",
    "ux_record_insight",
    "ux_record_song_receipt",
    "ux_record_read",
    "ux_record_decision",
    "ux_record_impression",
    "ux_record_vision_review",
}

_IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
_MAX_INLINE_IMAGES = 8
_MAX_INLINE_IMAGE_BYTES = 4 * 1024 * 1024


def _text(payload: Any) -> list[types.ContentBlock]:
    return [types.TextContent(type="text", text=json.dumps(payload, indent=2, sort_keys=True))]


def _path_arg(arguments: dict[str, Any], key: str) -> Path:
    return workspace_path(arguments[key])


def _workspace_arg(arguments: dict[str, Any]) -> Path:
    value = arguments.get("workspace")
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("workspace must be the absolute path of the conversation workspace")
    root = workspace_path(value)
    if not root.is_dir():
        raise ValueError("workspace must be an existing directory")
    return root


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as image_file:
        for chunk in iter(lambda: image_file.read(64 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _render_content(
    payload: dict[str, Any], renders: list[RenderResult]
) -> list[types.ContentBlock]:
    inline_images: list[dict[str, Any]] = []
    images: list[types.ImageContent] = []
    for render in renders:
        path = render.output
        if render.status != "ok" or path is None:
            continue
        mime = _IMAGE_MIME.get(path.suffix.lower())
        if mime is None:
            continue
        entry: dict[str, Any] = {
            "path": str(path),
            "sha256": None,
            "attached": False,
            "image_identity": (
                render.image_identity.model_dump() if render.image_identity is not None else None
            ),
            "identity_status": "unknown",
        }
        if len(images) >= _MAX_INLINE_IMAGES:
            try:
                entry["sha256"] = _file_sha256(path)
            except OSError:
                entry["reason"] = "unavailable"
            else:
                entry["reason"] = "image_limit_reached"
        else:
            try:
                if path.stat().st_size > _MAX_INLINE_IMAGE_BYTES:
                    entry["sha256"] = _file_sha256(path)
                    entry["reason"] = "over_4_mib"
                else:
                    data = path.read_bytes()
                    if len(data) > _MAX_INLINE_IMAGE_BYTES:
                        entry["sha256"] = hashlib.sha256(data).hexdigest()
                        entry["reason"] = "over_4_mib"
                    else:
                        entry["sha256"] = hashlib.sha256(data).hexdigest()
                        entry["attached"] = True
                        images.append(
                            types.ImageContent(
                                type="image",
                                data=base64.b64encode(data).decode("ascii"),
                                mime_type=mime,
                            )
                        )
            except OSError:
                entry["reason"] = "unavailable"
        if render.image_identity is not None and entry["sha256"] is not None:
            if (
                Path(render.image_identity.path).resolve() == path.resolve()
                and render.image_identity.sha256 == entry["sha256"]
            ):
                entry["identity_status"] = "bound"
            else:
                if entry["attached"]:
                    images.pop()
                entry["attached"] = False
                entry["identity_status"] = "mismatch"
                entry["reason"] = "source_identity_mismatch"
        inline_images.append(entry)
    payload["inline_images"] = inline_images
    return [
        types.TextContent(
            type="text",
            text=json.dumps(payload, indent=2, sort_keys=True),
        ),
        *images,
    ]


def _liaison_image_renders(status: LiaisonStatus, workspace: Path) -> list[RenderResult]:
    renders: list[RenderResult] = []
    for entry in status.entries:
        if entry.state != "answered" or not entry.response_path:
            continue
        response_path = workspace_path(entry.response_path, workspace)
        response = UXResponse.model_validate_json(response_path.read_text(encoding="utf-8"))
        if response.content_sha256() != entry.response_sha256:
            raise ValueError(f"liaison response changed since status scan: {entry.response_path}")
        for artifact in response.artifacts:
            image = workspace_path(artifact.path, workspace)
            if image.suffix.lower() in _IMAGE_MIME:
                identity = ImageIdentity(
                    path=str(image.resolve()),
                    sha256=artifact.sha256,
                    owner_plugin=response.responder,
                    origin="liaison-response",
                )
                renders.append(RenderResult(image, image, "ok", "", identity))
    return renders


def _record_scoped_tool(name: str) -> bool:
    return name.startswith("ux_record") or name in {"ux_work_checkpoint", "ux_review_checkpoint"}


_WORKSPACE_TOOLS = _WRITE_TOOLS | {
    "ux_gates",
    "ux_author",
    "ux_request",
    "ux_delegate",
    "ux_propose",
    "ux_review_reconcile",
    "ux_produce",
    "ux_change_check",
    "ux_liaison_status",
}


def _scoped_schema(schema: dict[str, Any]) -> dict[str, Any]:
    return {
        **schema,
        "properties": {
            **schema.get("properties", {}),
            "workspace": {
                "type": "string",
                "description": "Absolute path of the selected conversation workspace.",
            },
        },
        "required": [*schema.get("required", []), "workspace"],
    }


def tool_specs() -> list[types.Tool]:
    specs: list[types.Tool] = []
    for name, schema in _SCHEMAS.items():
        specs.append(
            types.Tool(
                name=name,
                description=_DESCRIPTIONS[name],
                input_schema=(
                    _scoped_schema(schema)
                    if _record_scoped_tool(name) or name in _WORKSPACE_TOOLS
                    else schema
                ),
                annotations=types.ToolAnnotations(
                    title=name,
                    read_only_hint=name not in _WRITE_TOOLS,
                    destructive_hint=False,
                    idempotent_hint=name not in _APPEND_RECORD_TOOLS,
                    open_world_hint=False,
                ),
            )
        )
    return specs


async def list_tools(
    ctx: ServerRequestContext | None, params: types.PaginatedRequestParams | None
) -> types.ListToolsResult:
    return types.ListToolsResult(tools=tool_specs())


async def dispatch_tool(
    name: str, arguments: dict[str, Any]
) -> dict[str, Any] | list[types.ContentBlock]:
    if _record_scoped_tool(name):
        root = _workspace_arg(arguments)
        arguments = arguments.copy()
        arguments.pop("workspace")
        handlers = {
            "ux_work_checkpoint": lambda: work_checkpoint(arguments, root),
            "ux_review_checkpoint": lambda: review_checkpoint(arguments, root),
            "ux_record_decision": lambda: record_decision(arguments, root),
            "ux_record_impression": lambda: record_impression(arguments, root),
            "ux_record_vision_review": lambda: record_vision_review(arguments, root),
            "ux_records_status": lambda: records_summary(root),
            "ux_record_reconcile": lambda: record_reconcile(arguments, root),
            "ux_record_insight": lambda: record_insight(arguments, root),
            "ux_record_song_receipt": lambda: record_song_receipt(arguments, root),
            "ux_record_read": lambda: record_read(arguments, root),
            "ux_records_digest": lambda: records_digest(root),
            "ux_records_hub": lambda: records_hub(root),
            "ux_records_escalate": lambda: records_escalate(root),
            "ux_records_search": lambda: records_search(arguments, root),
        }
        return handlers[name]()
    if name == "ux_doctor":
        return run_doctor()
    if name == "ux_validate_contract":
        try:
            UXContract.model_validate(arguments["contract"])
        except (ValidationError, ValueError) as exc:
            return {"verdict": FAIL, "stage": "validate", "detail": str(exc)}
        return {"verdict": PASS, "stage": "validate"}
    if name == "ux_gates":
        root = _workspace_arg(arguments)
        contract = load_contract(workspace_path(arguments["contract_path"], root))
        report = run_gates(contract, root)
        return report.to_dict(contract)
    if name == "ux_author":
        root = _workspace_arg(arguments)
        contract_path = workspace_path(arguments["contract_path"], root)
        out_dir = workspace_path(arguments["out_dir"], root)
        contract = load_contract(contract_path)
        name = contract_path.stem.removesuffix(".ux")
        directory = workspace_path(arguments.get("liaison_dir") or "liaison", root)
        report = run_gates(contract, root)
        reject_symlinks(out_dir)
        paths = write_projections(contract, name, out_dir)
        renders = render_all(out_dir, fmts=("svg", "png")) if arguments.get("render") else []
        write_provenance(contract, paths, out_dir)
        write_report(contract, report, out_dir, renders, workspace=root, liaison_dir=directory)
        payload = report.to_dict(contract)
        return _render_content(payload, renders) if arguments.get("render") else payload
    if name == "ux_from_ruby":
        root = _workspace_arg(arguments)
        out = workspace_path(arguments["out"], root)
        result = contract_from_ruby(workspace_path(arguments["source"], root))
        if result.contract is None:
            return {"verdict": FAIL, "stage": "from-ruby", "detail": result.detail}
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(
            json.dumps(result.contract.model_dump(by_alias=True), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return {"verdict": PASS, "stage": "from-ruby", "contract": str(out)}
    if name == "ux_import":
        root = _workspace_arg(arguments)
        contract_path = workspace_path(arguments["contract_path"], root)
        source_path = workspace_path(arguments["file"], root)
        contract = load_contract(contract_path)
        contract = import_source(contract, arguments["system"], source_path)
        contract_path.write_text(
            json.dumps(contract.model_dump(by_alias=True), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return {"verdict": PASS, "imports": [r.model_dump() for r in contract.imports]}
    if name == "ux_request":
        workspace = _workspace_arg(arguments)
        contract_path = workspace_path(arguments["contract_path"], workspace)
        liaison_dir = workspace_path(arguments.get("liaison_dir") or "liaison", workspace)
        try:
            contract = load_contract(contract_path)
            request = build_request(
                contract,
                id=arguments["id"],
                target_agent=arguments["target_agent"],
                stage=arguments["stage"],
                risk=arguments["risk"],
                purpose=arguments["purpose"],
                rationale=arguments.get("rationale", ""),
                requested_changes=arguments["requested_changes"],
                inputs=arguments.get("inputs", []),
                expected_deliverables=arguments["expected_deliverables"],
                acceptance=arguments["acceptance"],
                depends_on=arguments.get("depends_on", []),
                workspace=workspace,
            )
            workspace_path(liaison_dir / f"{request.id}.ux-request.json", workspace)
            path = write_request(request, liaison_dir, replace=arguments.get("replace", False))
            liaison_rel = liaison_dir.relative_to(workspace).as_posix()
            brief = delegation_brief(request, liaison_rel)
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "request", "detail": str(exc)}
        return {"verdict": PASS, "request": str(path), "delegate": brief}
    if name == "ux_delegate":
        workspace = _workspace_arg(arguments)
        liaison_dir = workspace_path(arguments.get("liaison_dir") or "liaison", workspace)
        try:
            request_path = workspace_path(
                liaison_dir / f"{arguments['request_id']}.ux-request.json", workspace
            )
            request = load_request(request_path)
            liaison_rel = liaison_dir.relative_to(workspace).as_posix()
            brief = delegation_brief(request, liaison_rel)
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "delegate", "detail": str(exc)}
        return {"verdict": PASS, "request": str(request_path), "delegate": brief}
    if name == "ux_propose":
        workspace = _workspace_arg(arguments)
        contract_path = workspace_path(arguments["contract_path"], workspace)
        proposals_path = workspace_path(arguments["proposals_path"], workspace)
        out_dir = workspace_path(arguments["out_dir"], workspace)
        try:
            contract = load_contract(contract_path)
            proposals = ProposalSet.model_validate(
                json.loads(proposals_path.read_text(encoding="utf-8"))
            )
            name_stem = proposals_path.stem.removesuffix(".ux-proposals")
            reject_symlinks(out_dir)
            paths = write_triage(
                contract,
                proposals,
                out_dir,
                name_stem,
                contract_path=contract_path,
                workspace=workspace,
            )
            blocked = [t.id for t in triage(contract, proposals) if t.status != "auto_send"]
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "propose", "detail": str(exc)}
        return {
            "verdict": PASS,
            "stage": "propose",
            "written": {k: str(p) for k, p in paths.items()},
            "blocked": blocked,
        }
    if name == "ux_mruby_check":
        result = mruby_check(_path_arg(arguments, "source"))
        return {"verdict": PASS if result.status == "ok" else FAIL, "detail": result.detail}
    if name == "ux_review_reconcile":
        workspace = _workspace_arg(arguments)
        contract_path = workspace_path(arguments["contract_path"], workspace)
        out_dir = workspace_path(arguments["out_dir"], workspace)
        try:
            contract = load_contract(contract_path)
            report = run_gates(contract, workspace)
            records, malformed = load_visual_reviews(out_dir)
            findings = reconcile_findings(contract, report, records)
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "review-reconcile", "detail": str(exc)}
        return {
            "verdict": PASS,
            "stage": "review-reconcile",
            "findings": [f.model_dump() for f in findings],
            "malformed": [str(p) for p in malformed],
        }
    if name == "ux_produce":
        workspace = _workspace_arg(arguments)
        plan_path = workspace_path(arguments["plan_path"], workspace)
        liaison = workspace_path(arguments.get("liaison_dir") or "liaison", workspace)
        out_dir = workspace_path(arguments["out_dir"], workspace)
        try:
            reject_symlinks(out_dir)
            plan = load_plan(plan_path)
            report = run_production_gates(
                plan,
                workspace,
                liaison,
            )
            paths = write_production(
                plan,
                report,
                plan_path.name.removesuffix(".production.json"),
                out_dir,
                plan_path,
                workspace,
                liaison,
            )
            renders = render_all(out_dir, fmts=("svg", "png")) if arguments.get("render") else []
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "produce", "detail": str(exc)}
        payload = report.to_dict(plan, plan_sha256(plan_path))
        payload["written"] = {k: str(p) for k, p in sorted(paths.items())}
        if arguments.get("render"):
            payload["renders"] = [
                {
                    "source": str(render.source),
                    "output": str(render.output) if render.output else None,
                    "status": render.status,
                    "detail": render.detail,
                }
                for render in renders
            ]
            return _render_content(payload, renders)
        return payload
    if name == "ux_change_check":
        from .changes import check_eco

        workspace = _workspace_arg(arguments)
        return check_eco(workspace_path(arguments["eco_path"], workspace), workspace)
    if name == "ux_liaison_status":
        workspace = _workspace_arg(arguments)
        liaison_dir = workspace_path(arguments.get("liaison_dir") or "liaison", workspace)
        try:
            status = liaison_status(liaison_dir, workspace)
            renders = (
                _liaison_image_renders(status, workspace) if arguments.get("attach_images") else []
            )
            if arguments.get("image_details"):
                if not arguments.get("attach_images"):
                    raise ValueError("image_details requires attach_images")
                renders = with_image_details(
                    renders,
                    [ImageDetail.model_validate(d) for d in arguments["image_details"]],
                    workspace,
                )
        except (OSError, ValueError) as exc:
            return {"verdict": FAIL, "stage": "liaison", "detail": str(exc)}
        payload = status.model_dump()
        payload["verdict"] = PASS
        payload["stage"] = "liaison"
        return _render_content(payload, renders) if arguments.get("attach_images") else payload
    if name == "ux_intake_reconcile":
        contract_path = _path_arg(arguments, "contract_path")
        out_dir = _path_arg(arguments, "out_dir")
        try:
            contract = load_contract(contract_path)
            records, malformed = load_intake_records(out_dir)
            recon = reconcile_intake(contract, records)
            recon.malformed = [str(p) for p in malformed]
        except (OSError, ValueError, ValidationError) as exc:
            return {"verdict": FAIL, "stage": "intake-reconcile", "detail": str(exc)}
        payload = recon.model_dump()
        payload["verdict"] = PASS
        payload["stage"] = "intake-reconcile"
        return payload
    if name == "ux_render":
        root = _workspace_arg(arguments)
        directory = workspace_path(arguments["dir"], root)
        reject_symlinks(directory)
        results = render_all(directory, fmts=("svg", "png"))
        results = with_image_details(
            results,
            [ImageDetail.model_validate(d) for d in arguments.get("image_details", [])],
            root,
        )
        return _render_content(
            {
                "verdict": PASS,
                "renders": [
                    {
                        "source": str(r.source),
                        "output": str(r.output) if r.output else None,
                        "status": r.status,
                        "detail": r.detail,
                    }
                    for r in results
                ],
            },
            results,
        )
    return {"verdict": FAIL, "detail": f"unknown tool {name}"}


async def call_tool(
    ctx: ServerRequestContext | None, params: types.CallToolRequestParams
) -> types.CallToolResult:
    name, arguments = params.name, params.arguments or {}
    spec = next((tool for tool in tool_specs() if tool.name == name), None)
    if spec is not None:
        errors = sorted(
            Draft202012Validator(spec.input_schema).iter_errors(  # pyright: ignore[reportUnknownMemberType]
                arguments
            ),
            key=lambda error: list(error.absolute_path),
        )
        if errors:
            first = errors[0]
            key = ".".join(str(part) for part in first.absolute_path)
            message = first.message if not key else f"'{key}': {first.message}"
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=f"Input validation error: {message}")],
                is_error=True,
            )
    if name not in _SCHEMAS:
        return types.CallToolResult(
            content=_text({"verdict": FAIL, "detail": f"unknown tool {name}"}),
            is_error=True,
        )
    try:
        payload = await dispatch_tool(name, arguments or {})
    except Exception as exc:
        return types.CallToolResult(
            content=_text(
                {
                    "verdict": FAIL,
                    "detail": f"{name} error: {exc}",
                    "error_type": type(exc).__name__,
                }
            ),
            is_error=True,
        )
    return types.CallToolResult(content=payload if isinstance(payload, list) else _text(payload))


async def _run() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            InitializationOptions(
                server_name=f"ux-mcp/{__version__}",
                server_version=__version__,
                capabilities=server.get_capabilities(
                    notification_options=NotificationOptions(),
                    experimental_capabilities={},
                ),
            ),
        )


server: Server = Server(f"ux-mcp/{__version__}", on_list_tools=list_tools, on_call_tool=call_tool)


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
