"""LangGraph StateGraph definition for the AutoKB pipeline."""

from __future__ import annotations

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
)
from autokb.pipeline.state import PipelineState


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


def run_pipeline(markdown_path: str) -> dict:
    """Run the complete pipeline on a markdown file.

    Args:
        markdown_path: Path to the markdown file to process.

    Returns:
        Final state dict with results.
    """
    compiled = compile_graph()

    initial_state: PipelineState = {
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

    result = compiled.invoke(initial_state)
    return result