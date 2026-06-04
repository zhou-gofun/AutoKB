"""Pipeline state definition using TypedDict for LangGraph."""

from __future__ import annotations

from typing import Annotated, Any

from langgraph.graph import add_messages

from autokb.models.schemas import (
    ArbitrationResult,
    ImageDescription,
    ImageInfo,
    ParseStrategy,
)


def merge_dicts(left: dict, right: dict) -> dict:
    """Reducer to merge dictionaries."""
    return {**left, **right}


def extend_list(left: list, right: list) -> list:
    """Reducer to extend lists."""
    return left + right


class PipelineState(dict):
    """State for the knowledge base construction pipeline.

    This is a TypedDict-like class that holds all data flowing through the graph.
    """

    # Input
    markdown_path: str
    raw_markdown: str

    # Parsed data
    images: list[ImageInfo]

    # Layer 1: Strategies per image
    strategies: dict[str, ParseStrategy]  # image_id -> strategy

    # Layer 2: Descriptions from multiple models per image
    descriptions: dict[str, dict[str, ImageDescription]]  # image_id -> {model: desc}

    # Layer 3: Final arbitration per image
    arbitration_results: dict[str, ArbitrationResult]  # image_id -> result

    # Final output
    enhanced_markdown: str
    chunks: list[dict[str, Any]]

    # Tracking
    processed_images: list[str]
    failed_images: list[str]
    needs_review_images: list[str]
    errors: list[str]
