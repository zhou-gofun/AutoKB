"""LangGraph StateGraph definition for the AutoKB pipeline."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.console import Console

from langgraph.graph import END, StateGraph

from autokb.pipeline.nodes import (
    node_arbitrate,
    node_build_chunks,
    node_describe_model_a,
    node_describe_model_b,
    node_generate_strategies,
    node_index_to_store,
    node_load_markdown,
    node_parse_markdown,
    set_checkpoint_context,
)
from autokb.pipeline.state import PipelineState, merge_dicts, extend_list

if TYPE_CHECKING:
    from autokb.checkpoint.manager import CheckpointManager

console = Console()

# Keys that use reducers in PipelineState
_DICT_KEYS = {"strategies", "descriptions", "arbitration_results"}
_LIST_KEYS = {"processed_images", "failed_images", "needs_review_images", "errors"}


def _apply_state_update(current_state: dict, node_output: dict) -> None:
    """Apply a node's output to the current state, respecting reducers."""
    for key, value in node_output.items():
        if key in _DICT_KEYS and key in current_state:
            current_state[key] = merge_dicts(current_state[key], value)
        elif key in _LIST_KEYS and key in current_state:
            current_state[key] = extend_list(current_state[key], value)
        else:
            current_state[key] = value


def should_continue(state: PipelineState) -> str:
    """Conditional edge: check if we have images to process."""
    images = state.get("images", [])
    if not images:
        return "end"
    return "continue"


def build_graph() -> StateGraph:
    """Build the AutoKB pipeline graph.

    Flow:
    1. Load markdown file
    2. Parse to extract images
    3. [Conditional: if no images, skip to end]
    4. Generate strategies (Layer 1)
    5. Describe with multiple models in parallel (Layer 2)
    6. Arbitrate results (Layer 3)
    7. Build enhanced chunks
    8. Index to vector store
    """
    builder = StateGraph(PipelineState)

    # Add nodes
    builder.add_node("load_markdown", node_load_markdown)
    builder.add_node("parse_markdown", node_parse_markdown)
    builder.add_node("generate_strategies", node_generate_strategies)
    builder.add_node("describe_model_a", node_describe_model_a)
    builder.add_node("describe_model_b", node_describe_model_b)
    builder.add_node("arbitrate", node_arbitrate)
    builder.add_node("build_chunks", node_build_chunks)
    builder.add_node("index_to_store", node_index_to_store)

    # Define edges
    builder.set_entry_point("load_markdown")
    builder.add_edge("load_markdown", "parse_markdown")

    # Conditional: skip processing if no images
    builder.add_conditional_edges(
        "parse_markdown",
        should_continue,
        {
            "continue": "generate_strategies",
            "end": END,
        },
    )

    # Layer 1 -> Layer 2 (fan-out to parallel models)
    builder.add_edge("generate_strategies", "describe_model_a")
    builder.add_edge("generate_strategies", "describe_model_b")

    # Layer 2 -> Layer 3 (fan-in to arbitration)
    builder.add_edge("describe_model_a", "arbitrate")
    builder.add_edge("describe_model_b", "arbitrate")

    # Layer 3 -> Build chunks -> Index
    builder.add_edge("arbitrate", "build_chunks")
    builder.add_edge("build_chunks", "index_to_store")
    builder.add_edge("index_to_store", END)

    return builder


def compile_graph() -> any:
    """Compile the graph for execution."""
    graph = build_graph()
    return graph.compile()


def _make_initial_state(markdown_path: str) -> PipelineState:
    """Create a fresh initial pipeline state."""
    return {
        "markdown_path": markdown_path,
        "raw_markdown": "",
        "images": [],
        "strategies": {},
        "descriptions": {},
        "arbitration_results": {},
        "enhanced_markdown": "",
        "chunks": [],
        "processed_images": [],
        "failed_images": [],
        "needs_review_images": [],
        "errors": [],
    }


def run_pipeline(
    markdown_path: str,
    checkpoint_manager: CheckpointManager | None = None,
    initial_state: dict | None = None,
) -> dict:
    """Run the complete pipeline on a markdown file.

    Args:
        markdown_path: Path to the markdown file to process.
        checkpoint_manager: Optional checkpoint manager for resume support.
        initial_state: Optional pre-loaded state (from a checkpoint) to resume from.

    Returns:
        Final state dict with results.
    """
    from autokb.checkpoint.manager import compute_checkpoint_id

    compiled = compile_graph()

    # Determine checkpoint ID
    checkpoint_id: str | None = None
    if checkpoint_manager:
        checkpoint_id = compute_checkpoint_id(markdown_path)
        # Set checkpoint context on nodes module so they can save per-image
        set_checkpoint_context(checkpoint_manager, checkpoint_id)

    # Build initial state
    if initial_state is not None:
        state = dict(initial_state)
        # Ensure markdown_path is current
        state["markdown_path"] = markdown_path
    else:
        state = _make_initial_state(markdown_path)

    # Run the pipeline using streaming for per-node checkpoint saves
    current_state = dict(state)

    try:
        for event in compiled.stream(current_state, stream_mode="updates"):
            for node_name, node_output in event.items():
                # Merge node output into current state using reducers
                _apply_state_update(current_state, node_output)

                # Save per-node checkpoint
                if checkpoint_manager and checkpoint_id:
                    checkpoint_manager.save(
                        checkpoint_id,
                        current_state,
                        node_name,
                        source_file=markdown_path,
                    )
                    console.print(f"  [dim]Checkpoint saved after: {node_name}[/dim]")
    except Exception:
        # Save whatever progress we have before re-raising
        if checkpoint_manager and checkpoint_id:
            checkpoint_manager.save(
                checkpoint_id, current_state, "interrupted", source_file=markdown_path
            )
            console.print("[yellow]Pipeline interrupted. Checkpoint saved.[/yellow]")
        raise

    # Mark checkpoint as completed on success
    if checkpoint_manager and checkpoint_id:
        checkpoint_manager.mark_completed(checkpoint_id)
        set_checkpoint_context(None, None)

    return current_state