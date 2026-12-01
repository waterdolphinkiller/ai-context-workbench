"""CLI for AI Context Workbench (ContextForge).

Usage:
  contextforge init "Project Name"
  contextforge add <project_id> <path_or_url> [--mode auto|fast|docling]
  contextforge compare <file_path>
  contextforge quality <project_id>
  contextforge dedup <project_id> [--threshold 0.82]
  contextforge budget <project_id> [--profile claude-sonnet-5.5]
  contextforge conflicts <project_id>
  contextforge snapshot <project_id> [--label "v1"]
  contextforge diff <project_id> <from_v> <to_v>
  contextforge search <project_id> <query>
  contextforge build <project_id> --out context-pack.zip [--format zip|folder|md|jsonl|csv] [--variant full|optimized]
  contextforge serve [--host 127.0.0.1] [--port 8765]
  contextforge mcp [--db ./workbench.db] [--project <id>]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from contextforge.service import WorkbenchService


def default_db_path() -> Path:
    env_db = os.environ.get("CONTEXTFORGE_DB")
    if env_db:
        return Path(env_db)
    return Path.cwd() / ".contextforge" / "workbench.db"


def _print_json(obj: object) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="contextforge",
        description="AI Context Workbench (ContextForge) — Local-first AI Context Preparation Studio CLI",
    )
    p.add_argument("--db", type=str, default=None, help="Path to SQLite database (default: ./.contextforge/workbench.db)")
    sub = p.add_subparsers(dest="command", required=True)

    # init
    sp = sub.add_parser("init", help="Create a new context project")
    sp.add_argument("name", help="Project name")
    sp.add_argument("--description", default="", help="Project description")
    sp.add_argument("--profile", default="claude-sonnet-5.5", help="Target model profile")

    # list-projects
    sub.add_parser("projects", help="List all projects")

    # add
    sp = sub.add_parser("add", help="Add a file, folder, URL, or YouTube transcript to a project")
    sp.add_argument("project_id", help="Target project ID")
    sp.add_argument("target", help="Local file/folder path or http(s) URL")
    sp.add_argument("--mode", default="auto", choices=["auto", "fast", "markitdown", "docling", "native-structural"])
    sp.add_argument("--title", default=None, help="Optional custom source title")
    sp.add_argument("--priority", type=int, default=5, help="Source priority 1-10")
    sp.add_argument("--locked", action="store_true", help="Lock source against budget downsampling")

    # compare
    sp = sub.add_parser("compare", help="Compare multiple parsers (Docling, MarkItDown, Native) on a local file")
    sp.add_argument("file_path", help="Path to local file")

    # quality
    sp = sub.add_parser("quality", help="Show Extraction Quality Scorecard for a project")
    sp.add_argument("project_id", help="Project ID")

    # dedup
    sp = sub.add_parser("dedup", help="Scan project sources for duplicates and boilerplate")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("--threshold", type=float, default=0.82)

    # budget
    sp = sub.add_parser("budget", help="Show model-aware token budget breakdown")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("--profile", default=None)

    # conflicts
    sp = sub.add_parser("conflicts", help="Detect potential numeric/pricing/parameter conflicts across sources")
    sp.add_argument("project_id", help="Project ID")

    # snapshot
    sp = sub.add_parser("snapshot", help="Create a versioned snapshot of the project")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("--label", default="")

    # diff
    sp = sub.add_parser("diff", help="Compare two project versions")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("from_version", type=int)
    sp.add_argument("to_version", type=int)

    # search
    sp = sub.add_parser("search", help="Full-text search across project context chunks")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("query", help="Search query")
    sp.add_argument("--limit", type=int, default=10)

    # build
    sp = sub.add_parser(
        "pack",
        help="One command: pack files, folders and URLs for Claude (XML or Project), NotebookLM or Markdown",
    )
    sp.add_argument("inputs", nargs="+", help="Files, folders (packed file by file) and http(s) URLs")
    sp.add_argument("--for", dest="target", default="claude-xml", choices=["claude-xml", "claude-project", "notebooklm", "markdown"])
    sp.add_argument("--out", required=True, help="Output file (claude-xml, markdown; '-' = stdout) or folder / .zip (claude-project, notebooklm)")
    sp.add_argument("--profile", default="claude-sonnet-5.5", help="Model profile used for token counts")
    sp.add_argument("--include", action="append", default=[], help="Only pack files matching this glob (repeatable)")
    sp.add_argument("--exclude", action="append", default=[], help="Skip files matching this glob (repeatable; .gitignore is read too)")
    sp.add_argument("--max-file-bytes", type=int, default=2_000_000, help="Skip files larger than this")
    sp.add_argument("--max-sources", type=int, default=50, help="NotebookLM: maximum number of source files")
    sp.add_argument("--max-words", type=int, default=500_000, help="NotebookLM: maximum words per source file")
    sp.add_argument("--mode", default="auto", choices=["auto", "fast", "markitdown", "docling", "native-structural"])
    sp.add_argument("--no-redact", action="store_true", help="Disable secret redaction")

    sp = sub.add_parser("build", help="Export a Context Pack (zip, folder, md, jsonl, csv)")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("--out", required=True, help="Output file or directory path")
    sp.add_argument("--format", default="zip", choices=["zip", "folder", "md", "jsonl", "csv"])
    sp.add_argument("--variant", default="full", choices=["full", "optimized"])
    sp.add_argument("--profile", default=None)
    sp.add_argument("--fit-budget", action="store_true")
    sp.add_argument("--no-redact", action="store_true", help="Disable secret redaction")

    # serve
    sp = sub.add_parser("serve", help="Start the local AI Context Workbench web studio & REST API")
    sp.add_argument("--host", default="127.0.0.1")
    sp.add_argument("--port", type=int, default=8765)

    # run-workflow
    sp = sub.add_parser("run-workflow", help="Execute a declarative workflow.yaml pipeline")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("workflow_yaml", help="Path to workflow.yaml")

    # plugins
    sub.add_parser("plugins", help="List registered parsers, stages, exporters, and providers")

    # watch
    sp = sub.add_parser("watch", help="Watch a local folder and incrementally sync changes into a project")
    sp.add_argument("project_id", help="Project ID")
    sp.add_argument("folder", help="Local directory path to watch")
    sp.add_argument("--interval", type=float, default=2.0, help="Poll interval in seconds")

    # mcp
    sp = sub.add_parser("mcp", help="Run the read-only JSON-RPC stdio MCP server")
    sp.add_argument("--project", action="append", default=None, help="Authorize specific project ID(s)")

    return p


def _run_pack(args: argparse.Namespace) -> int:
    from contextforge.ai_targets import pack_inputs, render
    from contextforge.exporter import export_context_pack_folder, export_context_pack_zip

    try:
        result = pack_inputs(
            args.inputs,
            target=args.target,
            profile_id=args.profile,
            include=args.include,
            exclude=args.exclude,
            sanitize_secrets=not args.no_redact,
            mode=args.mode,
            max_file_bytes=args.max_file_bytes,
        )
        extra = {"max_sources": args.max_sources, "max_words": args.max_words} if args.target == "notebooklm" else {}
        output = render(result, name=Path(args.inputs[0]).name or "Context", **extra)
    except (FileNotFoundError, ValueError) as exc:
        print(f"contextforge pack: {exc}", file=sys.stderr)
        return 2

    summary = result.summary()
    if isinstance(output, str):
        if args.out == "-":
            sys.stdout.write(output)
            print(json.dumps(summary, indent=2, ensure_ascii=False), file=sys.stderr)
            return 0
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(output, encoding="utf-8")
    elif args.out.lower().endswith(".zip"):
        export_context_pack_zip(output, Path(args.out))
    else:
        export_context_pack_folder(output, Path(args.out))
    summary["out"] = str(Path(args.out).resolve())
    _print_json(summary)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    db_path = Path(args.db) if args.db else default_db_path()

    if args.command == "serve":
        os.environ["CONTEXTFORGE_DB"] = str(db_path)
        import uvicorn
        from apps.server.main import create_app

        app = create_app(db_path=db_path)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    if args.command == "mcp":
        from contextforge.mcp_server import run_stdio_server

        run_stdio_server(db_path=db_path, allowed_projects=args.project)
        return 0

    if args.command == "pack":
        return _run_pack(args)

    svc = WorkbenchService(db_path=db_path)
    try:
        if args.command == "init":
            proj = svc.create_project(name=args.name, description=args.description, target_profile=args.profile)
            _print_json(proj.model_dump())
            return 0

        if args.command == "watch":
            from contextforge.watcher import FolderWatcher
            import time as _time
            w = FolderWatcher(svc, args.project_id, Path(args.folder), poll_interval_sec=args.interval)
            w.start()
            print(f"Watching {args.folder} for project {args.project_id} (Ctrl+C to stop)...", flush=True)
            try:
                while True:
                    _time.sleep(1.0)
            except KeyboardInterrupt:
                w.stop()
            return 0

        if args.command == "plugins":
            _print_json(svc.list_plugins())
            return 0

        if args.command == "run-workflow":
            spec = svc.pipeline.load_yaml(Path(args.workflow_yaml))
            _print_json(svc.run_workflow(args.project_id, spec))
            return 0

        if args.command == "projects":
            _print_json([p.model_dump() for p in svc.list_projects()])
            return 0

        if args.command == "add":
            target = args.target
            if target.startswith("http://") or target.startswith("https://"):
                src = svc.add_source(
                    project_id=args.project_id,
                    url=target,
                    title=args.title,
                    mode=args.mode,
                    priority=args.priority,
                    locked=args.locked,
                )
            else:
                src = svc.add_source(
                    project_id=args.project_id,
                    file_path=Path(target),
                    title=args.title,
                    mode=args.mode,
                    priority=args.priority,
                    locked=args.locked,
                )
            summary = src.model_dump(exclude={"blocks"})
            _print_json(summary)
            return 0

        if args.command == "compare":
            rep = svc.compare_parsers(Path(args.file_path))
            _print_json(rep.model_dump())
            return 0

        if args.command == "quality":
            reps = svc.get_quality_reports(args.project_id)
            _print_json([r.model_dump() for r in reps])
            return 0

        if args.command == "dedup":
            rep = svc.run_deduplication(args.project_id, similarity_threshold=args.threshold)
            _print_json(rep.model_dump())
            return 0

        if args.command == "budget":
            rep = svc.get_token_budget(args.project_id, profile_id=args.profile)
            _print_json(rep.model_dump())
            return 0

        if args.command == "conflicts":
            items = svc.detect_conflicts(args.project_id)
            _print_json([c.model_dump() for c in items])
            return 0

        if args.command == "snapshot":
            ver = svc.snapshot_version(args.project_id, label=args.label)
            _print_json(ver.model_dump())
            return 0

        if args.command == "diff":
            diff = svc.compare_versions(args.project_id, args.from_version, args.to_version)
            _print_json(diff.model_dump())
            return 0

        if args.command == "search":
            hits = svc.search_context(args.project_id, args.query, limit=args.limit)
            _print_json(
                [
                    {
                        "chunk_id": h.chunk_id,
                        "source_id": h.source_id,
                        "source_title": h.source_title,
                        "locator": h.provenance.format_locator(),
                        "token_count": h.token_count,
                        "preview": h.text[:280],
                    }
                    for h in hits
                ]
            )
            return 0

        if args.command == "build":
            out = Path(args.out)
            kwargs = {
                "pack_variant": args.variant,
                "profile_id": args.profile,
                "fit_budget": args.fit_budget,
                "sanitize_secrets": not args.no_redact,
            }
            if args.format == "zip":
                svc.export_zip(args.project_id, output_path=out, **kwargs)
            elif args.format == "folder":
                svc.export_folder(args.project_id, output_dir=out, **kwargs)
            elif args.format == "md":
                _, files, _ = svc.build_context_pack(args.project_id, **kwargs)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(files["context.md"], encoding="utf-8")
            elif args.format == "jsonl":
                data = svc.export_jsonl(args.project_id, **kwargs)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(data, encoding="utf-8")
            elif args.format == "csv":
                data = svc.export_csv(args.project_id, **kwargs)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(data, encoding="utf-8")

            manifest, _, _ = svc.build_context_pack(args.project_id, **kwargs)
            _print_json({"status": "exported", "output": str(out), "format": args.format, "manifest": manifest.model_dump()})
            return 0

    finally:
        svc.close()

    return 1


if __name__ == "__main__":
    sys.exit(main())
