"""AutoKB CLI - Command line interface for knowledge base construction."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

console = Console()


def _run_pipeline_with_result_display(
    markdown_path: str,
    checkpoint_manager: "CheckpointManager | None" = None,
    initial_state: dict | None = None,
) -> int:
    """Run the pipeline and display results. Returns exit code."""
    from autokb.pipeline.graph import run_pipeline
    from autokb.models.schemas import IngestResult

    try:
        result = run_pipeline(
            markdown_path,
            checkpoint_manager=checkpoint_manager,
            initial_state=initial_state,
        )

        # Build result summary
        summary = IngestResult(
            source_file=markdown_path,
            total_images=len(result.get("images", [])),
            processed_images=len(result.get("processed_images", [])),
            total_chunks=len(result.get("chunks", [])),
            chunks_indexed=len(result.get("chunks", [])),
            low_confidence_images=result.get("needs_review_images", []),
            errors=result.get("errors", []),
        )

        console.print("\n" + "=" * 60)
        console.print("[bold green]✓ Processing complete[/bold green]")
        console.print(f"  Images found: {summary.total_images}")
        console.print(f"  Images processed: {summary.processed_images}")
        console.print(f"  Chunks created: {summary.total_chunks}")

        if summary.low_confidence_images:
            console.print(
                f"  [yellow]Low confidence images: {len(summary.low_confidence_images)}[/yellow]"
            )
            for img_id in summary.low_confidence_images:
                console.print(f"    - {img_id}")

        if summary.errors:
            console.print(f"  [red]Errors: {len(summary.errors)}[/red]")
            for err in summary.errors:
                console.print(f"    - {err}")

        return 0

    except Exception as e:
        console.print(f"[red]Error: {e}[/red]")
        import traceback
        traceback.print_exc()
        return 1


def cmd_ingest(args: argparse.Namespace) -> int:
    """Ingest a single markdown file into the knowledge base."""
    from autokb.checkpoint.manager import CheckpointManager, compute_file_hash

    path = Path(args.file)
    if not path.exists():
        console.print(f"[red]Error: File not found: {path}[/red]")
        return 1

    manager = CheckpointManager()

    # Check for existing checkpoint (unless --force)
    if not getattr(args, "force", False):
        checkpoint = manager.find_for_file(str(path.resolve()))
        if checkpoint and checkpoint.status == "in_progress":
            console.print(
                f"[yellow]Found incomplete checkpoint from {checkpoint.updated_at}[/yellow]"
            )
            progress = checkpoint.progress
            console.print(f"  Last node: {progress.last_completed_node}")
            console.print(
                f"  L1: {progress.completed_images_l1}/{progress.total_images} images, "
                f"L2 model_a: {progress.completed_images_l2_model_a}/{progress.total_images}, "
                f"L2 model_b: {progress.completed_images_l2_model_b}/{progress.total_images}, "
                f"L3: {progress.completed_images_l3}/{progress.total_images}"
            )

            choice = console.input("[bold]Resume from checkpoint? [Y/n]: [/bold]").lower()
            if choice != "n":
                return cmd_resume(
                    argparse.Namespace(target=str(path), force=False)
                )
            else:
                # Delete the old checkpoint and start fresh
                manager.delete(checkpoint.checkpoint_id)
                console.print("[dim]Old checkpoint deleted. Starting fresh.[/dim]")
    else:
        # --force: delete any existing checkpoint
        checkpoint = manager.find_for_file(str(path.resolve()))
        if checkpoint:
            manager.delete(checkpoint.checkpoint_id)

    console.print(f"[bold blue]Processing: {path}[/bold blue]")
    console.print("=" * 60)

    return _run_pipeline_with_result_display(str(path), checkpoint_manager=manager)


def cmd_ingest_dir(args: argparse.Namespace) -> int:
    """Ingest all markdown files in a directory."""
    from autokb.checkpoint.manager import CheckpointManager

    directory = Path(args.directory)
    if not directory.exists():
        console.print(f"[red]Error: Directory not found: {directory}[/red]")
        return 1

    md_files = list(directory.glob("**/*.md"))
    if not md_files:
        console.print(f"[yellow]No markdown files found in {directory}[/yellow]")
        return 0

    console.print(f"[bold blue]Found {len(md_files)} markdown files[/bold blue]")
    console.print("=" * 60)

    # Get already-indexed sources for skip detection
    already_indexed: set[str] = set()
    if not getattr(args, "force", False):
        try:
            from autokb.vectorstore.chroma_store import ChromaStore
            store = ChromaStore()
            already_indexed = set(store.get_all_sources())
        except Exception:
            pass  # If store isn't available, just don't skip

    success = 0
    failed = 0
    skipped = 0

    for md_file in md_files:
        # Skip already-indexed files
        if str(md_file) in already_indexed or str(md_file.resolve()) in already_indexed:
            console.print(f"[dim]Skipping (already indexed): {md_file.name}[/dim]")
            skipped += 1
            continue

        console.print(f"\n[bold]Processing: {md_file.relative_to(directory)}[/bold]")
        manager = CheckpointManager()
        exit_code = _run_pipeline_with_result_display(str(md_file), checkpoint_manager=manager)
        if exit_code == 0:
            success += 1
        else:
            failed += 1

    console.print("\n" + "=" * 60)
    parts = [f"{success} succeeded"]
    if skipped:
        parts.append(f"{skipped} skipped")
    parts.append(f"{failed} failed")
    console.print(f"[bold]Summary: {', '.join(parts)}[/bold]")
    return 0 if failed == 0 else 1


def cmd_query(args: argparse.Namespace) -> int:
    """Query the knowledge base."""
    from autokb.vectorstore.chroma_store import ChromaStore

    store = ChromaStore()
    results = store.query(args.question, k=args.top_k)

    if not results:
        console.print("[yellow]No results found.[/yellow]")
        return 0

    console.print(f"\n[bold]Found {len(results)} results:[/bold]\n")

    for i, result in enumerate(results, 1):
        content = result["content"][:500]
        if len(result["content"]) > 500:
            content += "..."

        source = result["metadata"].get("source", "unknown")
        score = result["score"]

        console.print(f"[bold cyan]Result {i}[/bold cyan] (score: {score:.4f})")
        console.print(f"[dim]Source: {source}[/dim]")
        console.print(f"{content}\n")
        console.print("-" * 40 + "\n")

    return 0


def cmd_status(args: argparse.Namespace) -> int:
    """Show knowledge base status."""
    from autokb.vectorstore.chroma_store import ChromaStore
    from autokb.checkpoint.manager import CheckpointManager

    store = ChromaStore()
    count = store.get_collection_count()
    sources = store.get_all_sources()

    console.print("\n[bold]AutoKB Knowledge Base Status[/bold]")
    console.print("=" * 40)

    table = Table(title="Statistics")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Total Documents", str(count))
    table.add_row("Source Files", str(len(sources)))
    console.print(table)

    if sources and args.verbose:
        console.print("\n[bold]Source Files:[/bold]")
        for source in sources:
            console.print(f"  - {source}")

    # Show checkpoint summary
    try:
        manager = CheckpointManager()
        in_progress = manager.list_checkpoints(status="in_progress")
        if in_progress:
            console.print(f"\n[yellow]In-progress checkpoints: {len(in_progress)}[/yellow]")
            if args.verbose:
                for cp in in_progress:
                    p = cp.progress
                    console.print(
                        f"  - {cp.checkpoint_id}: {cp.source_file} "
                        f"(L1:{p.completed_images_l1}/{p.total_images} "
                        f"L3:{p.completed_images_l3}/{p.total_images})"
                    )
    except Exception:
        pass

    return 0


def cmd_clear(args: argparse.Namespace) -> int:
    """Clear the knowledge base (or a specific source)."""
    from autokb.vectorstore.chroma_store import ChromaStore

    store = ChromaStore()

    if args.source:
        deleted = store.delete_by_source(args.source)
        console.print(f"[green]Deleted {deleted} documents from: {args.source}[/green]")
    else:
        if args.yes or console.input(
            "[bold red]Delete all documents? [y/N]: [/bold red]"
        ).lower() == "y":
            # Delete collection and recreate
            store._store.delete_collection()
            store._store = store._load_or_create()
            console.print("[green]Knowledge base cleared.[/green]")
        else:
            console.print("[yellow]Cancelled.[/yellow]")

    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    """Resume from a checkpoint."""
    from autokb.checkpoint.manager import (
        CheckpointManager,
        compute_checkpoint_id,
        compute_file_hash,
    )

    manager = CheckpointManager()

    # --list mode
    if getattr(args, "list", False):
        checkpoints = manager.list_checkpoints()
        if not checkpoints:
            console.print("[yellow]No checkpoints found.[/yellow]")
            return 0

        table = Table(title="Checkpoints")
        table.add_column("ID", style="cyan")
        table.add_column("Source", style="green")
        table.add_column("Status", style="yellow")
        table.add_column("Last Node", style="white")
        table.add_column("Progress (L1/L3)", style="white")
        table.add_column("Updated", style="dim")

        for cp in checkpoints:
            p = cp.progress
            table.add_row(
                cp.checkpoint_id,
                Path(cp.source_file).name if cp.source_file else "?",
                cp.status,
                p.last_completed_node,
                f"{p.completed_images_l1}/{p.total_images} | {p.completed_images_l3}/{p.total_images}",
                cp.updated_at[:19] if cp.updated_at else "",
            )

        console.print(table)
        return 0

    # Resolve target to checkpoint ID
    target = args.target
    if target.startswith("cp_"):
        checkpoint_id = target
    else:
        # Treat as file path
        resolved = Path(target).resolve()
        checkpoint_id = compute_checkpoint_id(str(resolved))

    # Load the checkpoint
    try:
        checkpoint = manager.load(checkpoint_id)
    except FileNotFoundError:
        console.print(f"[red]No checkpoint found for: {target}[/red]")
        console.print("[dim]Use 'autokb resume --list' to see available checkpoints.[/dim]")
        return 1

    if checkpoint.status == "completed":
        console.print("[yellow]This checkpoint is already completed.[/yellow]")
        return 0

    # Verify source file still exists
    source_path = checkpoint.source_file
    if not Path(source_path).exists():
        console.print(f"[red]Source file not found: {source_path}[/red]")
        console.print("[dim]Cannot resume without the source file.[/dim]")
        return 1

    # Check if source file has changed
    current_hash = compute_file_hash(source_path)
    if current_hash != checkpoint.source_file_hash and not getattr(args, "force", False):
        console.print("[yellow]Warning: Source file has changed since checkpoint was created.[/yellow]")
        console.print("[dim]Results may be inconsistent for changed images.[/dim]")
        choice = console.input("[bold]Continue anyway? [y/N]: [/bold]").lower()
        if choice != "y":
            console.print("[yellow]Cancelled.[/yellow]")
            return 0

    # Display resume info
    progress = checkpoint.progress
    console.print(f"[bold blue]Resuming: {Path(source_path).name}[/bold blue]")
    console.print(f"  Checkpoint: {checkpoint_id}")
    console.print(
        f"  Progress: L1 {progress.completed_images_l1}/{progress.total_images}, "
        f"L2a {progress.completed_images_l2_model_a}/{progress.total_images}, "
        f"L2b {progress.completed_images_l2_model_b}/{progress.total_images}, "
        f"L3 {progress.completed_images_l3}/{progress.total_images}"
    )
    console.print("=" * 60)

    return _run_pipeline_with_result_display(
        source_path,
        checkpoint_manager=manager,
        initial_state=checkpoint.pipeline_state,
    )


def main() -> int:
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        prog="autokb",
        description="AutoKB - Automated Knowledge Base Construction",
    )
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    # ingest command
    ingest_parser = subparsers.add_parser("ingest", help="Ingest a markdown file")
    ingest_parser.add_argument("file", help="Path to markdown file")
    ingest_parser.add_argument(
        "--force", action="store_true", help="Force fresh ingest, ignoring existing checkpoint"
    )
    ingest_parser.set_defaults(func=cmd_ingest)

    # ingest-dir command
    ingest_dir_parser = subparsers.add_parser(
        "ingest-dir", help="Ingest all markdown files in a directory"
    )
    ingest_dir_parser.add_argument("directory", help="Path to directory")
    ingest_dir_parser.add_argument(
        "--force", action="store_true", help="Force re-ingest already-indexed files"
    )
    ingest_dir_parser.set_defaults(func=cmd_ingest_dir)

    # query command
    query_parser = subparsers.add_parser("query", help="Query the knowledge base")
    query_parser.add_argument("question", help="Query question")
    query_parser.add_argument(
        "-k", "--top-k", type=int, default=5, help="Number of results"
    )
    query_parser.set_defaults(func=cmd_query)

    # status command
    status_parser = subparsers.add_parser("status", help="Show knowledge base status")
    status_parser.add_argument("-v", "--verbose", action="store_true", help="Show details")
    status_parser.set_defaults(func=cmd_status)

    # clear command
    clear_parser = subparsers.add_parser("clear", help="Clear the knowledge base")
    clear_parser.add_argument("--source", help="Clear only this source file")
    clear_parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation")
    clear_parser.set_defaults(func=cmd_clear)

    # resume command
    resume_parser = subparsers.add_parser("resume", help="Resume from a checkpoint")
    resume_parser.add_argument(
        "target", nargs="?", default="", help="Checkpoint ID (cp_...) or source file path"
    )
    resume_parser.add_argument(
        "--list", action="store_true", help="List all checkpoints"
    )
    resume_parser.add_argument(
        "--force", action="store_true", help="Resume even if source file changed"
    )
    resume_parser.set_defaults(func=cmd_resume)

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
