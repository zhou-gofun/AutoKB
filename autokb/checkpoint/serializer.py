"""Serialize/deserialize PipelineState to/from JSON-safe dicts."""

from __future__ import annotations

from typing import Any

from autokb.models.schemas import (
    ArbitrationResult,
    ImageDescription,
    ImageInfo,
    ParseStrategy,
)


# Registry mapping PipelineState field names to their Pydantic types.
# For nested dicts (descriptions), a dict with "_nested" flag is used.
_SERIALIZATION_REGISTRY: dict[str, type | dict[str, Any]] = {
    "images": ImageInfo,
    "strategies": ParseStrategy,
    "descriptions": {"_nested": True, "inner_type": ImageDescription},
    "arbitration_results": ArbitrationResult,
}


def serialize_state(state: dict) -> dict:
    """Serialize a PipelineState dict to a JSON-safe dict.

    Converts Pydantic model instances to plain dicts via model_dump(mode="json").
    """
    result: dict[str, Any] = {}

    for key, value in state.items():
        reg = _SERIALIZATION_REGISTRY.get(key)

        if reg is None:
            # Scalar or already-plain types — pass through
            result[key] = value
            continue

        if isinstance(reg, dict) and reg.get("_nested"):
            # Nested dict: descriptions -> {image_id: {model_name: ImageDescription}}
            inner_type = reg["inner_type"]
            result[key] = _serialize_nested_dict(value, inner_type)
        elif isinstance(reg, type) and isinstance(value, list):
            # List of Pydantic models (e.g. images)
            result[key] = [item.model_dump(mode="json") for item in value]
        elif isinstance(reg, type) and isinstance(value, dict):
            # Dict of Pydantic models (e.g. strategies, arbitration_results)
            result[key] = {
                k: v.model_dump(mode="json") if hasattr(v, "model_dump") else v
                for k, v in value.items()
            }
        else:
            result[key] = value

    return result


def deserialize_state(data: dict) -> dict:
    """Deserialize a JSON-safe dict back to a PipelineState dict.

    Reconstructs Pydantic model instances from plain dicts via model_validate().
    """
    result: dict[str, Any] = {}

    for key, value in data.items():
        reg = _SERIALIZATION_REGISTRY.get(key)

        if reg is None:
            result[key] = value
            continue

        if isinstance(reg, dict) and reg.get("_nested"):
            inner_type = reg["inner_type"]
            result[key] = _deserialize_nested_dict(value, inner_type)
        elif isinstance(reg, type) and isinstance(value, list):
            result[key] = [reg.model_validate(item) for item in value]
        elif isinstance(reg, type) and isinstance(value, dict):
            result[key] = {
                k: reg.model_validate(v) if isinstance(v, dict) else v
                for k, v in value.items()
            }
        else:
            result[key] = value

    return result


def _serialize_nested_dict(data: dict, inner_type: type) -> dict:
    """Serialize a nested dict where leaf values are Pydantic models.

    Used for descriptions: {image_id: {model_name: ImageDescription}}
    """
    result: dict[str, Any] = {}
    for outer_key, inner_dict in data.items():
        if isinstance(inner_dict, dict):
            result[outer_key] = {
                inner_key: (
                    v.model_dump(mode="json") if hasattr(v, "model_dump") else v
                )
                for inner_key, v in inner_dict.items()
            }
        else:
            result[outer_key] = inner_dict
    return result


def _deserialize_nested_dict(data: dict, inner_type: type) -> dict:
    """Deserialize a nested dict where leaf values should become Pydantic models.

    Used for descriptions: {image_id: {model_name: ImageDescription_dict}}
    """
    result: dict[str, Any] = {}
    for outer_key, inner_dict in data.items():
        if isinstance(inner_dict, dict):
            result[outer_key] = {
                inner_key: (
                    inner_type.model_validate(v) if isinstance(v, dict) else v
                )
                for inner_key, v in inner_dict.items()
            }
        else:
            result[outer_key] = inner_dict
    return result
