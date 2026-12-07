"""python -m ux_creator — deterministic CLI entry points.

Subcommands: doctor, gates, author, render, import, from-ruby, mruby-check,
mruby-manifest,
request, propose, review-record, review-reconcile, liaison, produce,
delegate, intake-record, intake-reconcile, record.

Every subcommand prints a JSON verdict object and exits 0 only on
"pass"/"ok"; fail-closed throughout.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, cast

from pydantic import ValidationError

from . import __version__
from .advisory import (
    TouchpointCandidate,
    VisualFinding,
    load_intake_records,
    load_visual_reviews,
    reconcile_findings,
    reconcile_intake,
    write_intake_record,
    write_visual_review,
    write_visual_review_not_applicable,
)
from .contract import load_contract
from .delegation import delegation_brief
from .doctor import run_doctor
from .gates import FAIL, PASS, run_gates
from .imports import import_source
from .mruby_api import (
    api_problems,
    detect_classes,
    render_api_doc,
    spec_problems,
)
from .mruby_manifest import (
    MrubyRequires,
    build_manifest,
    list_ruby_sources,
    manifest_problems,
    render_manifest,
)
from .production import load_plan, plan_sha256, run_production_gates, write_production
from .projections import write_projections, write_provenance
from .proposals import ProposalSet, triage, write_triage
from .records import (
    RECORDERS,
    record_vision_review,
    records_digest,
    records_search,
    records_summary,
)
from .render import render_all
from .report import write_report
from .requests import build_request, load_request, write_request, write_sister_requests
from .responses import liaison_status
from .review_checkpoint import review_checkpoint
from .ruby_bridge import contract_from_ruby, mruby_check
from .sisters import PRODUCT_STAGES, TARGET_AGENTS
from .vrp_hub import escalate as records_escalate
from .vrp_hub import hub as records_hub
from .work_checkpoint import work_checkpoint
from .workspace import workspace_path, workspace_root


def _print(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _fail(stage: str, exc: Exception) -> int:
    _print({"verdict": FAIL, "stage": stage, "detail": str(exc)})
    return 1


def _cmd_doctor(_args: argparse.Namespace) -> int:
    report = run_doctor()
    _print(report)
    return 0 if report["verdict"] == PASS else 1


def _cmd_gates(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("load", exc)
    root = Path(args.workspace) if args.workspace else workspace_root()
    report = run_gates(contract, root)
    if args.out:
        from .report import write_report as _write

        _write(
            contract,
            report,
            Path(args.out),
            workspace=root,
            liaison_dir=Path(args.liaison_dir) if args.liaison_dir else None,
        )
    _print(report.to_dict(contract))
    return 0 if report.verdict == PASS else 1


def _cmd_author(args: argparse.Namespace) -> int:
    """Full projection pass: gates → projections → renders → report."""
    try:
        contract = load_contract(args.contract)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("load", exc)
    out_dir = Path(args.out)
    name = Path(args.contract).stem.removesuffix(".ux")
    root = Path(args.workspace) if args.workspace else workspace_root()
    report = run_gates(contract, root)
    paths = write_projections(contract, name, out_dir)
    renders = render_all(out_dir, fmts=("svg", "png")) if args.render else []
    write_provenance(contract, paths, out_dir)
    write_report(
        contract,
        report,
        out_dir,
        renders,
        workspace=root,
        liaison_dir=Path(args.liaison_dir) if args.liaison_dir else None,
    )
    _print(report.to_dict(contract))
    return 0 if report.verdict == PASS else 1


def _cmd_render(args: argparse.Namespace) -> int:
    results = render_all(Path(args.dir), fmts=("svg", "png"))
    _print(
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
        }
    )
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(args.contract)
        contract = import_source(contract, args.system, Path(args.file))
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("import", exc)
    Path(args.contract).write_text(
        json.dumps(contract.model_dump(by_alias=True), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _print(
        {
            "verdict": PASS,
            "stage": "import",
            "imports": [r.model_dump(by_alias=True) for r in contract.imports],
        }
    )
    return 0


def _cmd_from_ruby(args: argparse.Namespace) -> int:
    result = contract_from_ruby(Path(args.source))
    if result.contract is None:
        _print({"verdict": FAIL, "stage": "from-ruby", "detail": result.detail})
        return 1
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(result.contract.model_dump(by_alias=True), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    _print({"verdict": PASS, "stage": "from-ruby", "contract": str(out)})
    return 0


def _cmd_mruby_check(args: argparse.Namespace) -> int:
    result = mruby_check(Path(args.source))
    _print(
        {
            "verdict": PASS if result.status == "ok" else FAIL,
            "stage": "mruby-check",
            "detail": result.detail,
        }
    )
    return 0 if result.status == "ok" else 1


def _cmd_mruby_manifest(args: argparse.Namespace) -> int:
    directory = Path(args.dir).resolve()
    root = Path(args.root).resolve()
    if not directory.is_dir():
        _print(
            {
                "verdict": FAIL,
                "stage": "mruby-manifest",
                "detail": f"{directory} is not a directory",
            }
        )
        return 1
    out = Path(args.out) if args.out else directory / f"{args.product}.mruby-manifest.json"
    if args.check:
        problems = manifest_problems(out, root) if out.is_file() else [f"{out.name} missing"]
        _print(
            {
                "verdict": FAIL if problems else PASS,
                "stage": "mruby-manifest",
                "problems": problems,
                "manifest": str(out),
            }
        )
        return 1 if problems else 0
    sources = list_ruby_sources(directory)
    if not sources:
        _print(
            {
                "verdict": FAIL,
                "stage": "mruby-manifest",
                "detail": f"no *.rb sources under {directory}",
            }
        )
        return 1
    requires = MrubyRequires(float=args.float) if args.float is not None else None
    manifest = build_manifest(args.product, sources, root, requires)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_manifest(manifest), encoding="utf-8")
    _print(
        {
            "verdict": PASS,
            "stage": "mruby-manifest",
            "manifest": str(out),
            "files": len(manifest.files),
            "requires": manifest.requires.model_dump(),
            "classes": manifest.classes,
        }
    )
    return 0


def _cmd_mruby_api(args: argparse.Namespace) -> int:
    spec_path = Path(args.spec)
    problems, spec = spec_problems(spec_path)
    if spec is None:
        _print({"verdict": FAIL, "stage": "mruby-api", "problems": problems})
        return 1
    ruby_dir = Path(args.ruby_dir)
    sources = list_ruby_sources(ruby_dir) if ruby_dir.is_dir() else []
    manifest_classes: list[str] = []
    manifest_path = Path(args.manifest) if args.manifest else None
    if manifest_path is not None and manifest_path.is_file():
        try:
            manifest_classes = json.loads(manifest_path.read_text(encoding="utf-8")).get(
                "classes", []
            )
        except (OSError, json.JSONDecodeError) as exc:
            problems.append(f"{manifest_path.name} unreadable: {exc}")
    else:
        for source in sources:
            manifest_classes += detect_classes(source.read_text(encoding="utf-8", errors="replace"))
    problems += api_problems(spec, spec_path, sources, manifest_classes)
    if args.check:
        _print(
            {
                "verdict": FAIL if problems else PASS,
                "stage": "mruby-api",
                "problems": problems,
                "spec": str(spec_path),
                "classes": [c.name for c in spec.classes],
            }
        )
        return 1 if problems else 0
    doc_out = Path(args.doc_out) if args.doc_out else spec_path.with_suffix(".md")
    if problems:
        _print(
            {
                "verdict": FAIL,
                "stage": "mruby-api",
                "problems": problems,
                "spec": str(spec_path),
            }
        )
        return 1
    doc_out.write_text(render_api_doc(spec), encoding="utf-8")
    _print(
        {
            "verdict": PASS,
            "stage": "mruby-api",
            "spec": str(spec_path),
            "doc": str(doc_out),
            "classes": [c.name for c in spec.classes],
        }
    )
    return 0
    return 0


def _cmd_request(args: argparse.Namespace) -> int:
    try:
        workspace = workspace_path(args.workspace or ".", workspace_root())
        liaison_dir = (
            workspace_path(args.liaison_dir, workspace)
            if args.liaison_dir
            else workspace / "liaison"
        )
        contract = load_contract(args.contract)
        request = build_request(
            contract,
            id=args.id,
            target_agent=args.target,
            stage=args.stage,
            risk=args.risk,
            purpose=args.purpose,
            rationale=args.rationale,
            requested_changes=args.change,
            inputs=args.input,
            expected_deliverables=args.deliverable,
            acceptance=args.accept,
            depends_on=args.depends_on,
            workspace=workspace,
        )
        path = write_request(request, liaison_dir, replace=args.replace)
        liaison_rel = liaison_dir.relative_to(workspace).as_posix()
        brief = delegation_brief(request, liaison_rel)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("request", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "request",
            "request": str(path),
            "delegate": brief,
        }
    )
    return 0


def _cmd_request_batch(args: argparse.Namespace) -> int:
    try:
        workspace = workspace_path(args.workspace or ".", workspace_root())
        draft = workspace_path(args.draft, workspace)
        contract = load_contract(workspace_path(args.contract, workspace))
        liaison_dir = workspace_path(args.liaison_dir or "liaison", workspace)
        paths = write_sister_requests(
            contract, workspace, liaison_dir, draft.read_text(encoding="utf-8")
        )
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("request-batch", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "request-batch",
            "requests": {
                target: path.relative_to(workspace).as_posix() for target, path in paths.items()
            },
        }
    )
    return 0


def _cmd_delegate(args: argparse.Namespace) -> int:
    try:
        workspace = workspace_path(args.workspace or ".", workspace_root())
        liaison_dir = (
            workspace_path(args.liaison_dir, workspace)
            if args.liaison_dir
            else workspace / "liaison"
        )
        request_path = workspace_path(liaison_dir / f"{args.request_id}.ux-request.json", workspace)
        request = load_request(request_path)
        liaison_rel = liaison_dir.relative_to(workspace).as_posix()
        brief = delegation_brief(request, liaison_rel)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("delegate", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "delegate",
            "request": str(request_path),
            "delegate": brief,
        }
    )
    return 0


def _cmd_propose(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(args.contract)
        proposals = ProposalSet.model_validate(
            json.loads(Path(args.proposals).read_text(encoding="utf-8"))
        )
        name = Path(args.proposals).stem.removesuffix(".ux-proposals")
        workspace = workspace_path(args.workspace or ".", workspace_root())
        paths = write_triage(
            contract,
            proposals,
            Path(args.out_dir),
            name,
            contract_path=Path(args.contract),
            workspace=workspace,
        )
        blocked = [t.id for t in triage(contract, proposals) if t.status != "auto_send"]
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("propose", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "propose",
            "written": {k: str(p) for k, p in paths.items()},
            "blocked": blocked,
        }
    )
    return 0


def _cmd_intake_record(args: argparse.Namespace) -> int:
    try:
        candidates: list[TouchpointCandidate] = []
        for spec in cast("list[str]", args.touchpoint):
            head, _, evidence = spec.partition("=")
            cid, _, surface = head.partition("@")
            if not cid or not evidence:
                raise ValueError(f"--touchpoint expects ID[@SURFACE]=EVIDENCE, got {spec!r}")
            candidates.append(
                TouchpointCandidate(
                    id=cid,
                    surface=surface,
                    evidence=evidence,
                    confidence=args.confidence,
                )
            )
        path = write_intake_record(Path(args.image), candidates, model=args.model)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("intake-record", exc)
    _print({"verdict": PASS, "stage": "intake-record", "record": str(path)})
    return 0


def _cmd_intake_reconcile(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(args.contract)
        records, malformed = load_intake_records(Path(args.out_dir))
        recon = reconcile_intake(contract, records)
        recon.malformed = [str(p) for p in malformed]
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("intake-reconcile", exc)
    payload = recon.model_dump()
    payload["verdict"] = PASS
    payload["stage"] = "intake-reconcile"
    _print(payload)
    return 0


def _cmd_liaison(args: argparse.Namespace) -> int:
    try:
        workspace = workspace_path(args.workspace or ".", workspace_root())
        liaison_dir = (
            workspace_path(args.liaison_dir, workspace)
            if args.liaison_dir
            else workspace / "liaison"
        )
        status = liaison_status(liaison_dir, workspace)
    except (OSError, ValueError) as exc:
        return _fail("liaison", exc)
    payload = status.model_dump()
    payload["verdict"] = PASS
    payload["stage"] = "liaison"
    _print(payload)
    return 0


def _cmd_change(args: argparse.Namespace) -> int:
    from .changes import check_eco

    try:
        workspace = workspace_path(args.workspace or ".", workspace_root())
        payload = check_eco(workspace_path(args.eco, workspace), workspace)
    except (OSError, ValueError) as exc:
        return _fail("change", exc)
    _print(payload)
    return 0 if payload["verdict"] == PASS else 1


def _cmd_record(args: argparse.Namespace) -> int:
    if args.kind == "status":
        _print(records_summary())
        return 0
    if args.kind == "hub":
        _print(records_hub())
        return 0
    if args.kind == "escalate":
        _print(records_escalate())
        return 0
    if args.kind == "digest":
        _print(records_digest())
        return 0
    if args.kind == "search" and not args.json:
        _print(records_search({}))
        return 0
    try:
        payload: Any = json.loads(Path(args.json).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("record JSON must be an object")
        if args.kind == "search":
            _print(records_search(cast(dict[str, Any], payload)))
            return 0
        result = RECORDERS[args.kind](cast(dict[str, Any], payload))
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("record", exc)
    _print(result)
    return 0 if result.get("verdict") == PASS else 1


def _cmd_produce(args: argparse.Namespace) -> int:
    """Product-level plan: production gates → status projections."""
    try:
        plan_path = Path(args.plan)
        plan = load_plan(plan_path)
        workspace = workspace_path(args.workspace or ".", workspace_root())
        liaison_dir = (
            workspace_path(args.liaison_dir, workspace)
            if args.liaison_dir
            else workspace / "liaison"
        )
        report = run_production_gates(plan, workspace, liaison_dir)
        name = plan_path.name.removesuffix(".production.json")
        paths = write_production(
            plan, report, name, Path(args.out), plan_path, workspace, liaison_dir
        )
        renders = render_all(Path(args.out), fmts=("svg", "png")) if args.render else []
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("produce", exc)
    payload = report.to_dict(plan, plan_sha256(plan_path))
    payload["written"] = {k: str(p) for k, p in sorted(paths.items())}
    if args.render:
        payload["renders"] = [
            {
                "source": str(render.source),
                "output": str(render.output) if render.output else None,
                "status": render.status,
                "detail": render.detail,
            }
            for render in renders
        ]
    _print(payload)
    return 0 if report.verdict == PASS else 1


def _cmd_review_checkpoint(args: argparse.Namespace) -> int:
    payload = json.loads(workspace_path(args.json).read_text(encoding="utf-8"))
    result = review_checkpoint(payload)
    _print(result)
    return 0 if result["status"] == "collected" else 1


def _cmd_work_checkpoint(args: argparse.Namespace) -> int:
    payload = json.loads(workspace_path(args.json).read_text(encoding="utf-8"))
    result = work_checkpoint(payload)
    _print(result)
    return 0 if result["status"] == "collected" else 1


def _cmd_review_reconcile(args: argparse.Namespace) -> int:
    try:
        contract = load_contract(args.contract)
        report = run_gates(contract, Path(args.workspace or "."))
        records, malformed = load_visual_reviews(Path(args.out_dir))
        findings = reconcile_findings(contract, report, records)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("review-reconcile", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "review-reconcile",
            "findings": [f.model_dump() for f in findings],
            "malformed": [str(p) for p in malformed],
        }
    )
    return 0


def _cmd_review_record(args: argparse.Namespace) -> int:
    try:
        root = workspace_root()
        image = workspace_path(args.image, root)
        if args.not_applicable:
            if args.finding:
                raise ValueError(
                    "--finding cannot be used when the visual review is not applicable"
                )
            path = write_visual_review_not_applicable(image, args.checklist, args.summary)
            _print(
                {
                    "verdict": PASS,
                    "stage": "review-record",
                    "status": "not_applicable",
                    "record": str(path),
                }
            )
            return 0
        findings = [_parse_review_finding(spec) for spec in args.finding]
        if not args.vrp_json:
            raise ValueError(
                "--vrp-json is required: VRP v2 vision reviews need facets, claims and a lookback"
            )
        extra: Any = json.loads(Path(args.vrp_json).read_text(encoding="utf-8"))
        if not isinstance(extra, dict):
            raise ValueError("--vrp-json must hold a JSON object")
        model = args.model.strip() or "unspecified"
        severity_map = {"info": "info", "minor": "warning", "major": "error"}
        record = record_vision_review(
            {
                "image_path": image.relative_to(root).as_posix(),
                "model": model,
                "checklist": args.checklist.replace("_", "-"),
                "findings": [
                    {
                        "category": finding.category,
                        "severity": severity_map[finding.severity],
                        "note": (
                            f"{finding.observation} @ {finding.where}"
                            if finding.where
                            else finding.observation
                        ),
                    }
                    for finding in findings
                ],
                "impression": args.summary,
                **cast(dict[str, Any], extra),
            },
            root=root,
        )
        path = write_visual_review(image, args.checklist, args.summary, findings, model=model)
    except (OSError, ValueError, ValidationError) as exc:
        return _fail("review-record", exc)
    _print(
        {
            "verdict": PASS,
            "stage": "review-record",
            "record": str(path),
            "vision_record": record["path"],
        }
    )
    return 0


def _parse_review_finding(value: str) -> VisualFinding:
    category, first_sep, remaining = value.partition(":")
    severity, second_sep, remaining = remaining.partition(":")
    where, third_sep, observation = remaining.partition(":")
    if not first_sep or not second_sep or not third_sep:
        raise ValueError(f"--finding expects CATEGORY:SEVERITY:WHERE:OBSERVATION, got {value!r}")
    return VisualFinding.model_validate(
        {
            "category": category,
            "severity": severity,
            "where": where,
            "observation": observation,
        }
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ux_creator", description=__doc__)
    parser.add_argument("--version", action="version", version=f"ux-creator {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doctor", help="probe the tool environment")
    p.add_argument("--warn", action="store_true", help="report but always exit 0")
    p.set_defaults(func=_cmd_doctor)

    p = sub.add_parser("gates", help="run deterministic gates on a contract")
    p.add_argument("contract")
    p.add_argument("--out")
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir", help="request directory relative to the workspace")
    p.set_defaults(func=_cmd_gates)

    p = sub.add_parser("author", help="gates + projections + report")
    p.add_argument("contract")
    p.add_argument("--out", required=True)
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir", help="request directory relative to the workspace")
    p.add_argument("--render", action="store_true")
    p.set_defaults(func=_cmd_author)

    p = sub.add_parser("render", help="render all *.mmd/*.puml under a directory")
    p.add_argument("dir")
    p.set_defaults(func=_cmd_render)

    p = sub.add_parser("import", help="import a sibling contract file")
    p.add_argument("contract")
    p.add_argument(
        "--from", dest="system", required=True, choices=["circuit", "mech", "wire", "bard", "csv"]
    )
    p.add_argument("file")
    p.set_defaults(func=_cmd_import)

    p = sub.add_parser("from-ruby", help="compile a .ux.rb DSL file to .ux.json")
    p.add_argument("source")
    p.add_argument("--out", required=True)
    p.set_defaults(func=_cmd_from_ruby)

    p = sub.add_parser("mruby-check", help="mrbc -c syntax check on a Ruby snippet")
    p.add_argument("source")
    p.set_defaults(func=_cmd_mruby_check)

    p = sub.add_parser(
        "mruby-manifest",
        help="emit or check a *.mruby-manifest.json for mruby/c-bound .rb sources",
    )
    p.add_argument("--dir", required=True, help="directory holding the *.rb sources")
    p.add_argument("--product", required=True)
    p.add_argument("--out", help="manifest path (default: <dir>/<product>.mruby-manifest.json)")
    p.add_argument("--root", default=".", help="workspace root for file entries (default: cwd)")
    p.add_argument("--float", type=int, choices=[0, 1, 2], help="declared float level override")
    p.add_argument("--check", action="store_true", help="verify instead of writing (gate mode)")
    p.set_defaults(func=_cmd_mruby_manifest)

    p = sub.add_parser(
        "mruby-api",
        help="check a *.mruby-api.json device API spec and emit its API doc",
    )
    p.add_argument("spec", help="api/<name>.mruby-api.json")
    p.add_argument("--ruby-dir", default="ux", help="directory of ux *.rb sources")
    p.add_argument("--manifest", help="manifest to cross-check classes against")
    p.add_argument("--doc-out", help="api doc path (default: spec with .md suffix)")
    p.add_argument("--check", action="store_true", help="verify only (gate mode)")
    p.set_defaults(func=_cmd_mruby_api)

    p = sub.add_parser("request", help="write a ux-request.json for a sibling agent")
    p.add_argument("contract")
    p.add_argument("--id", required=True)
    p.add_argument("--target", required=True, choices=TARGET_AGENTS)
    p.add_argument("--stage", required=True, choices=PRODUCT_STAGES)
    p.add_argument("--risk", required=True, choices=["low", "high"])
    p.add_argument("--purpose", required=True)
    p.add_argument("--rationale", default="")
    p.add_argument("--change", action="append", required=True)
    p.add_argument("--input", action="append", default=[])
    p.add_argument("--deliverable", action="append", required=True)
    p.add_argument("--accept", action="append", required=True)
    p.add_argument("--depends-on", action="append", default=[])
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir")
    p.add_argument("--replace", action="store_true")
    p.set_defaults(func=_cmd_request)

    p = sub.add_parser("request-batch", help="validate and write requests for all ten sisters")
    p.add_argument("contract")
    p.add_argument("draft", help="workspace JSON array of sister request drafts")
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir")
    p.set_defaults(func=_cmd_request_batch)

    p = sub.add_parser("delegate", help="print the task-tool brief for a request")
    p.add_argument("request_id")
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir")
    p.set_defaults(func=_cmd_delegate)

    p = sub.add_parser("propose", help="QCD-triage a ux-proposals.json into ux-requests")
    p.add_argument("--contract", required=True)
    p.add_argument("--proposals", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--workspace")
    p.set_defaults(func=_cmd_propose)

    p = sub.add_parser("review-record", help="write a review-visual advisory record")
    p.add_argument("image")
    p.add_argument(
        "--checklist",
        required=True,
        choices=[
            "journey_map",
            "statechart",
            "wireframe",
            "intake_image",
            "service_blueprint",
            "emotion_curve",
            "production_plan",
            "sister_artifact",
        ],
    )
    p.add_argument("--summary", required=True)
    p.add_argument("--model", default="")
    p.add_argument(
        "--vrp-json",
        default=None,
        help="JSON object with the VRP v2 body (facets, claims, lookback, confidence, ...)",
    )
    p.add_argument(
        "--not-applicable",
        action="store_true",
        help="record that the image did not reach a vision-capable model",
    )
    p.add_argument(
        "--finding",
        action="append",
        default=[],
        help="CATEGORY:SEVERITY:WHERE:OBSERVATION (repeatable)",
    )
    p.set_defaults(func=_cmd_review_record)

    p = sub.add_parser(
        "review-reconcile", help="reconcile review-visual advisory findings with gates"
    )
    p.add_argument("--contract", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--workspace")
    p.set_defaults(func=_cmd_review_reconcile)

    p = sub.add_parser("liaison", help="report ux-request/ux-response liaison status")
    p.add_argument("--workspace")
    p.add_argument("--liaison-dir")
    p.set_defaults(func=_cmd_liaison)

    p = sub.add_parser("change", help="check an ECO closes its ECR (pins, gates, AI review)")
    p.add_argument("eco", help="<id>.eco.json")
    p.add_argument("--workspace")
    p.set_defaults(func=_cmd_change)

    p = sub.add_parser("produce", help="product-level plan gates + production status")
    p.add_argument("plan", help="<product>.production.json")
    p.add_argument("--out", required=True)
    p.add_argument("--workspace", default=None)
    p.add_argument("--liaison-dir", default=None, help="dir holding ux-request/ux-response files")
    p.add_argument("--render", action="store_true", help="render the production Mermaid plan")
    p.set_defaults(func=_cmd_produce)

    p = sub.add_parser("intake-record", help="write an intake-touchpoints advisory record")
    p.add_argument("image")
    p.add_argument(
        "--touchpoint",
        action="append",
        required=True,
        help="ID[@SURFACE]=EVIDENCE (repeatable)",
    )
    p.add_argument("--confidence", default="medium", choices=["low", "medium", "high"])
    p.add_argument("--model", default="")
    p.set_defaults(func=_cmd_intake_record)

    p = sub.add_parser("intake-reconcile", help="reconcile intake records against the contract")
    p.add_argument("--contract", required=True)
    p.add_argument("--out-dir", required=True)
    p.set_defaults(func=_cmd_intake_reconcile)

    p = sub.add_parser("review-checkpoint", help="collect bounded, SHA-bound review records")
    p.add_argument("--json", required=True, help="workspace JSON request for the checkpoint")
    p.set_defaults(func=_cmd_review_checkpoint)

    p = sub.add_parser("work-checkpoint", help="collect bounded design and sister-work evidence")
    p.add_argument(
        "--json", required=True, help="JSON action with the native coordinator session ID"
    )
    p.set_defaults(func=_cmd_work_checkpoint)

    p = sub.add_parser("record", help="append a VibeBB Record Protocol record")
    p.add_argument(
        "kind",
        choices=[
            "decision",
            "impression",
            "vision-review",
            "reconcile",
            "insight",
            "song-receipt",
            "read",
            "status",
            "digest",
            "hub",
            "escalate",
            "search",
        ],
    )
    p.add_argument("--json", default=None, help="JSON object file with the record fields")
    p.set_defaults(func=_cmd_record)

    args = parser.parse_args(argv)
    readers = {"status", "digest", "hub", "escalate", "search"}
    if args.command == "record" and args.kind not in readers and not args.json:
        parser.error(f"record {args.kind} requires --json")
    try:
        if args.command == "doctor" and getattr(args, "warn", False):
            report = run_doctor()
            _print(report)
            return 0
        return int(args.func(args))
    except Exception as exc:
        _print(
            {
                "verdict": FAIL,
                "stage": args.command,
                "detail": str(exc),
                "error_type": type(exc).__name__,
            }
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
