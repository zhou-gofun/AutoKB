"""AutoKB CLI - Command line interface for knowledge base construction."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from rich.console import Console
from rich.table import Table

console = Console()


def cmd_ingest(args: argparse.Namespace) -> int:
    """Ingest a single markdown file into the knowledge base."""
    from autokb.pipeline.graph import run_pipeline
    from autokb.models.schemas import IngestResult

    path = Path(args.file)
    if not path.exists():
        console.print(f"[red]Error: File not found: {path}[/red]")
        return 1

    console.print(f"[bold blue]Processing: {path}[/bold blue]")
    console.print("=" * 60)

    try:
        result = run_pipeline(str(path))

        # Build result summary
        summary = IngestResult(
            source_file=str(path),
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


def cmd_ingest_dir(args: argparse.Namespace) -> int:
    """Ingest all markdown files in a directory."""
    from autokb.pipeline.graph import run_pipeline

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

    success = 0
    failed = 0

    for md_file in md_files:
        console.print(f"\n[bold]Processing: {md_file.relative_to(directory)}[/bold]")
        try:
            result = run_pipeline(str(md_file))
            images = len(result.get("images", []))
            chunks = len(result.get("chunks", []))
            console.print(f"[green]✓ Done: {images} images, {chunks} chunks[/green]")
            success += 1
        except Exception as e:
            console.print(f"[red]✗ Failed: {e}[/red]")
            failed += 1

    console.print("\n" + "=" * 60)
    console.print(f"[bold]Summary: {success} succeeded, {failed} failed[/bold]")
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
    ingest_parser.set_defaults(func=cmd_ingest)

    # ingest-dir command
    ingest_dir_parser = subparsers.add_parser(
        "ingest-dir", help="Ingest all markdown files in a directory"
    )
    ingest_dir_parser.add_argument("directory", help="Path to directory")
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

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return 0

    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
