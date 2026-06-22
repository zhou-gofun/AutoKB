"""Pipeline node functions for LangGraph."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import TYPE_CHECKING

from rich.console import Console
from rich.progress import Progress

from autokb.ai.layer1_strategy import StrategyGenerator
from autokb.ai.layer2_description import DescriptionGenerator
from autokb.ai.layer3_arbitrator import Arbitrator, quick_arbitrate
from autokb.config import resolve_path, settings
from autokb.models.schemas import ImageInfo
from autokb.parser.markdown_parser import (
    build_enhanced_markdown,
    extract_images,
    split_to_chunks,
)
from autokb.pipeline.state import PipelineState

if TYPE_CHECKING:
    from autokb.checkpoint.manager import CheckpointManager

console = Console()

# Module-level checkpoint context (set before pipeline runs)
_checkpoint_manager: CheckpointManager | None = None
_checkpoint_id: str | None = None


def set_checkpoint_context(
    manager: CheckpointManager | None, checkpoint_id: str | None
) -> None:
    """Set the checkpoint manager and ID for this pipeline run."""
    global _checkpoint_manager, _checkpoint_id
    _checkpoint_manager = manager
    _checkpoint_id = checkpoint_id


def _save_checkpoint(state: dict, node_name: str, image_id: str | None = None) -> None:
    """Save a checkpoint if a manager is configured."""
    if _checkpoint_manager and _checkpoint_id:
        _checkpoint_manager.save(_checkpoint_id, state, node_name, image_id=image_id)


def node_load_markdown(state: PipelineState) -> dict:
    """Load markdown file from path."""
    path = Path(state["markdown_path"])
    if not path.exists():
        return {"errors": [f"File not found: {path}"], "raw_markdown": "", "images": []}

    raw_markdown = path.read_text(encoding="utf-8")
    console.print(f"[green]Loaded markdown:[/green] {path.name} ({len(raw_markdown)} chars)")

    return {"raw_markdown": raw_markdown}


def node_parse_markdown(state: PipelineState) -> dict:
    """Parse markdown to extract images and their context."""
    raw_markdown = state.get("raw_markdown", "")
    if not raw_markdown:
        return {"images": [], "errors": ["No markdown content to parse"]}

    images = extract_images(raw_markdown)
    console.print(f"[green]Found {len(images)} images[/green]")

    for img in images:
        console.print(f"  - {img.image_id}: {img.url[:60]}... ({'local' if img.is_local else 'remote'})")

    return {"images": images}


def node_generate_strategies(state: PipelineState) -> dict:
    """Layer 1: Generate parsing strategies for all images."""
    images: list[ImageInfo] = state.get("images", [])
    if not images:
        return {"strategies": {}, "errors": []}

    existing_strategies: dict = state.get("strategies", {})
    strategies = dict(existing_strategies)
    generator = None  # Lazy-init only if needed

    console.print("\n[bold cyan]=== Layer 1: Strategy Generation ===[/bold cyan]")

    for img in images:
        # Idempotent: skip already-processed images
        if img.image_id in strategies:
            console.print(f"  [dim]Skipping {img.image_id} (already processed)[/dim]")
            continue

        if generator is None:
            generator = StrategyGenerator()

        try:
            context = f"{img.context_before}\n{img.context_after}".strip()
            image_source = img.local_path or img.url

            console.print(f"  Generating strategy for {img.image_id}...")
            strategy = generator.generate(image_source, context)
            strategies[img.image_id] = strategy

            console.print(
                f"  [green]✓[/green] {img.image_id}: "
                f"type={strategy.image_type.value}, "
                f"domain={strategy.domain_hint}, "
                f"confidence={strategy.confidence.value}"
            )
        except Exception as e:
            console.print(f"  [red]✗[/red] {img.image_id}: {e}")
            # Store a minimal strategy for fallback
            from autokb.models.schemas import (
                Confidence,
                DescriptionStrategy,
                ImageType,
                ParseStrategy,
            )
            strategies[img.image_id] = ParseStrategy(
                image_type=ImageType.OTHER,
                type_reasoning=f"Strategy generation failed: {e}",
                domain_hint="通用",
                description_strategy=DescriptionStrategy(
                    focus_areas=["整体内容"],
                    critical_details=["可见元素"],
                    potential_pitfalls=["无法生成专用策略"],
                    output_structure="自由描述",
                ),
                validation_rules=[],
                confidence=Confidence.LOW,
                custom_prompt="请客观描述这张图片的所有可见内容，包括文字、图形、数据等。不确定的标注[不确定]。",
            )

        # Per-image checkpoint save
        current_state = dict(state)
        current_state["strategies"] = strategies
        _save_checkpoint(current_state, "generate_strategies", image_id=img.image_id)

    return {"strategies": strategies}


def node_describe_model_a(state: PipelineState) -> dict:
    """Layer 2: Model A description node."""
    return _describe_with_model(state, "model_a")


def node_describe_model_b(state: PipelineState) -> dict:
    """Layer 2: Model B description node."""
    return _describe_with_model(state, "model_b")


def _describe_with_model(state: PipelineState, slot: str) -> dict:
    """Shared logic for Layer 2 parallel model description."""
    images: list[ImageInfo] = state.get("images", [])
    strategies = state.get("strategies", {})
    existing_descriptions: dict = state.get("descriptions", {})

    console.print(f"\n[bold cyan]=== Layer 2: {slot} Description ===[/bold cyan]")

    descriptions: dict = dict(existing_descriptions)
    new_descriptions: dict = {}  # Only the new entries from this node
    generator = None
    model_name = None

    for img in images:
        strategy = strategies.get(img.image_id)
        if not strategy:
            continue

        # Lazy-init generator on first unprocessed image
        if generator is None:
            generator = DescriptionGenerator()
            available_models = list(generator._models.keys())
            if not available_models:
                return {"descriptions": {}, "errors": ["No models configured"]}
            model_idx = 0 if slot == "model_a" else min(1, len(available_models) - 1)
            model_name = available_models[model_idx]

        # Idempotent: skip if this model already described this image
        if img.image_id in descriptions and model_name in descriptions[img.image_id]:
            console.print(f"  [dim]Skipping {img.image_id} ({model_name}): already processed[/dim]")
            continue

        try:
            image_source = img.local_path or img.url
            result = generator._describe_single(model_name, image_source, strategy)

            if img.image_id not in descriptions:
                descriptions[img.image_id] = {}
            descriptions[img.image_id][model_name] = result

            # Track in new_descriptions for the reducer merge
            if img.image_id not in new_descriptions:
                new_descriptions[img.image_id] = {}
            new_descriptions[img.image_id][model_name] = result

            console.print(
                f"  [green]✓[/green] {img.image_id} ({model_name}): "
                f"{result.description[:50]}..."
            )
        except Exception as e:
            console.print(f"  [red]✗[/red] {img.image_id} ({model_name}): {e}")
            if img.image_id not in descriptions:
                descriptions[img.image_id] = {}

        # Per-image checkpoint save
        current_state = dict(state)
        current_state["descriptions"] = descriptions
        _save_checkpoint(current_state, f"describe_{slot}", image_id=img.image_id)

    return {"descriptions": new_descriptions}


def node_arbitrate(state: PipelineState) -> dict:
    """Layer 3: Arbitrate between model outputs."""
    images: list[ImageInfo] = state.get("images", [])
    strategies = state.get("strategies", {})
    descriptions: dict = state.get("descriptions", {})
    existing_arbitration: dict = state.get("arbitration_results", {})

    console.print("\n[bold cyan]=== Layer 3: Arbitration ===[/bold cyan]")

    arbitration_results = dict(existing_arbitration)
    new_arbitration_results = {}  # Only new entries from this node
    new_processed = []
    new_failed = []
    new_needs_review = []
    processed_images = list(state.get("processed_images", []))
    failed_images = list(state.get("failed_images", []))
    needs_review = list(state.get("needs_review_images", []))
    arbitrator = None  # Lazy-init only if needed

    for img in images:
        # Idempotent: skip already-arbitrated images
        if img.image_id in arbitration_results:
            console.print(f"  [dim]Skipping {img.image_id}: already arbitrated[/dim]")
            continue

        if arbitrator is None:
            arbitrator = Arbitrator()

        img_descriptions = descriptions.get(img.image_id, {})
        strategy = strategies.get(img.image_id)

        if not img_descriptions or not strategy:
            failed_images.append(img.image_id)
            new_failed.append(img.image_id)
            continue

        try:
            # Use LLM arbitration for 2+ model outputs, quick arbitrate for 1
            if len(img_descriptions) >= 2:
                result = arbitrator.arbitrate(strategy, img_descriptions)
            else:
                result = quick_arbitrate(img_descriptions, strategy)

            arbitration_results[img.image_id] = result
            new_arbitration_results[img.image_id] = result
            processed_images.append(img.image_id)
            new_processed.append(img.image_id)

            status = "[green]✓[/green]" if not result.needs_human_review else "[yellow]⚠[/yellow]"
            console.print(
                f"  {status} {img.image_id}: "
                f"confidence={result.confidence:.2f}"
                + (f" [needs review]" if result.needs_human_review else "")
            )

            if result.needs_human_review:
                needs_review.append(img.image_id)
                new_needs_review.append(img.image_id)

        except Exception as e:
            console.print(f"  [red]✗[/red] {img.image_id}: {e}")
            failed_images.append(img.image_id)
            new_failed.append(img.image_id)

        # Per-image checkpoint save
        current_state = dict(state)
        current_state["arbitration_results"] = arbitration_results
        current_state["processed_images"] = processed_images
        current_state["failed_images"] = failed_images
        current_state["needs_review_images"] = needs_review
        _save_checkpoint(current_state, "arbitrate", image_id=img.image_id)

    return {
        "arbitration_results": new_arbitration_results,
        "processed_images": new_processed,
        "failed_images": new_failed,
        "needs_review_images": new_needs_review,
    }


def node_build_chunks(state: PipelineState) -> dict:
    """Build enhanced markdown and split into chunks."""
    raw_markdown = state.get("raw_markdown", "")
    arbitration_results = state.get("arbitration_results", {})

    # Convert ArbitrationResult to dict format for build_enhanced_markdown
    arbitration_dicts = {}
    for img_id, result in arbitration_results.items():
        arbitration_dicts[img_id] = {
            "final_description": result.final_description,
            "confidence": result.confidence,
            "key_data": result.key_data,
        }

    enhanced = build_enhanced_markdown(raw_markdown, arbitration_dicts)
    source = state.get("markdown_path", "")
    chunks = split_to_chunks(enhanced, source=source)

    console.print(f"\n[green]Built {len(chunks)} chunks from enhanced markdown[/green]")

    return {"enhanced_markdown": enhanced, "chunks": chunks}


def node_index_to_store(state: PipelineState) -> dict:
    """Index chunks into Chroma vector store."""
    chunks = state.get("chunks", [])

    if not chunks:
        return {"errors": ["No chunks to index"]}

    from autokb.vectorstore.chroma_store import ChromaStore

    store = ChromaStore()
    indexed = store.add_chunks(chunks)

    console.print(f"\n[green]Indexed {indexed} chunks into vector store[/green]")

    return {}
