"""Pipeline state definition using TypedDict for LangGraph."""

from __future__ import annotations

from typing import Annotated, Any

from typing_extensions import TypedDict

from autokb.models.schemas import (
    ArbitrationResult,
    ImageDescription,
    ImageInfo,
    ParseStrategy,
)


def merge_dicts(left: dict, right: dict) -> dict:
    """Reducer to merge dictionaries with deep merge for nested dicts.

    For top-level keys present in both, if both values are dicts,
    recursively merge them. Otherwise right overrides left.
    """
    merged = dict(left)
    for key, right_val in right.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(right_val, dict):
            merged[key] = {**merged[key], **right_val}
        else:
            merged[key] = right_val
    return merged


def extend_list(left: list, right: list) -> list:
    """Reducer to extend lists."""
    return left + right


class PipelineState(TypedDict):
    """State for the knowledge base construction pipeline.

    Uses TypedDict so LangGraph can properly introspect Annotated reducers.
    Fields that are updated by parallel nodes must use Annotated reducers
    to allow concurrent writes (LangGraph InvalidUpdateError prevention).
    """

    # Input
    markdown_path: str
    raw_markdown: str

    # Parsed data
    images: list[ImageInfo]

    # Layer 1: Strategies per image
    strategies: Annotated[dict[str, ParseStrategy], merge_dicts]  # image_id -> strategy

    # Layer 2: Descriptions from multiple models per image
    # Updated concurrently by describe_model_a and describe_model_b
    descriptions: Annotated[dict[str, dict[str, ImageDescription]], merge_dicts]  # image_id -> {model: desc}

    # Layer 3: Final arbitration per image
    arbitration_results: Annotated[dict[str, ArbitrationResult], merge_dicts]  # image_id -> result

    # Final output
    enhanced_markdown: str
    chunks: list[dict[str, Any]]

    # Tracking — updated by multiple nodes, use list reducer
    processed_images: Annotated[list[str], extend_list]
    failed_images: Annotated[list[str], extend_list]
    needs_review_images: Annotated[list[str], extend_list]
    errors: Annotated[list[str], extend_list]
