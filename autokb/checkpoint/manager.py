"""Checkpoint manager: save, load, find, and clean up pipeline checkpoints."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from autokb.config import resolve_path, settings
from autokb.checkpoint.serializer import deserialize_state, serialize_state

CHECKPOINT_VERSION = 1


class ProgressInfo(BaseModel):
    """Progress metadata stored in a checkpoint."""

    last_completed_node: str = ""
    current_node: str = ""
    total_images: int = 0
    completed_images_l1: int = 0
    completed_images_l2_model_a: int = 0
    completed_images_l2_model_b: int = 0
    completed_images_l3: int = 0


class CheckpointData(BaseModel):
    """Full checkpoint record."""

    version: int = CHECKPOINT_VERSION
    checkpoint_id: str = ""
    status: str = "in_progress"  # "in_progress" | "completed"
    source_file: str = ""
    source_file_hash: str = ""
    source_file_size: int = 0
    created_at: str = ""
    updated_at: str = ""
    pipeline_state: dict[str, Any] = Field(default_factory=dict)
    progress: ProgressInfo = Field(default_factory=ProgressInfo)


def compute_file_hash(path: str) -> str:
    """Compute MD5 hash of a file's contents."""
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_checkpoint_id(file_path: str) -> str:
    """Compute a deterministic checkpoint ID from a file path."""
    digest = hashlib.md5(file_path.encode()).hexdigest()[:12]
    return f"cp_{digest}"


class CheckpointManager:
    """Manage pipeline checkpoints: save, load, find, delete."""

    def __init__(self, checkpoint_dir: Path | None = None) -> None:
        self._dir = checkpoint_dir or resolve_path(settings.checkpoint_dir)
        self._dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # Save
    # ------------------------------------------------------------------
    def save(
        self,
        checkpoint_id: str,
        state: dict,
        node_name: str,
        image_id: str | None = None,
        source_file: str | None = None,
    ) -> None:
        """Save a checkpoint with the current pipeline state.

        Args:
            checkpoint_id: Unique checkpoint identifier.
            state: Current PipelineState dict (with Pydantic instances).
            node_name: Name of the node that just completed.
            image_id: Optional image ID for per-image checkpoints.
            source_file: Path to source file (only needed for first save).
        """
        path = self._dir / f"{checkpoint_id}.json"

        # Load existing checkpoint metadata if present
        existing = self._load_raw(checkpoint_id)
        if existing:
            created_at = existing.get("created_at", _now_iso())
            src_file = existing.get("source_file", source_file or "")
            src_hash = existing.get("source_file_hash", "")
            src_size = existing.get("source_file_size", 0)
            progress = existing.get("progress", {})
        else:
            created_at = _now_iso()
            src_file = source_file or state.get("markdown_path", "")
            src_hash = compute_file_hash(src_file) if src_file and Path(src_file).exists() else ""
            src_size = Path(src_file).stat().st_size if src_file and Path(src_file).exists() else 0
            progress = {}

        # Update progress counters from state
        progress = self._update_progress(progress, state, node_name)

        checkpoint = {
            "version": CHECKPOINT_VERSION,
            "checkpoint_id": checkpoint_id,
            "status": "in_progress",
            "source_file": src_file,
            "source_file_hash": src_hash,
            "source_file_size": src_size,
            "created_at": created_at,
            "updated_at": _now_iso(),
            "pipeline_state": serialize_state(state),
            "progress": progress,
        }

        self._atomic_write(path, json.dumps(checkpoint, ensure_ascii=False, indent=2))

    # ------------------------------------------------------------------
    # Load
    # ------------------------------------------------------------------
    def load(self, checkpoint_id: str) -> CheckpointData:
        """Load a checkpoint and deserialize the pipeline state.

        Returns:
            CheckpointData with Pydantic model instances in pipeline_state.
        """
        raw = self._load_raw(checkpoint_id)
        if raw is None:
            raise FileNotFoundError(f"Checkpoint not found: {checkpoint_id}")

        if raw.get("version", 1) > CHECKPOINT_VERSION:
            raise ValueError(
                f"Checkpoint version {raw['version']} is newer than supported "
                f"version {CHECKPOINT_VERSION}. Please update AutoKB."
            )

        # Deserialize Pydantic models within pipeline_state
        raw["pipeline_state"] = deserialize_state(raw.get("pipeline_state", {}))

        return CheckpointData.model_validate(raw)

    # ------------------------------------------------------------------
    # Find
    # ------------------------------------------------------------------
    def find_for_file(self, file_path: str) -> CheckpointData | None:
        """Find an existing checkpoint for the given file path.

        Args:
            file_path: Path to the source markdown file.

        Returns:
            CheckpointData if found, None otherwise.
        """
        checkpoint_id = compute_checkpoint_id(file_path)
        path = self._dir / f"{checkpoint_id}.json"
        if path.exists():
            return self.load(checkpoint_id)
        return None

    # ------------------------------------------------------------------
    # List
    # ------------------------------------------------------------------
    def list_checkpoints(self, status: str | None = None) -> list[CheckpointData]:
        """List all checkpoints, optionally filtered by status."""
        results: list[CheckpointData] = []
        for path in sorted(self._dir.glob("cp_*.json")):
            try:
                data = self.load(path.stem)
                if status is None or data.status == status:
                    results.append(data)
            except Exception:
                # Skip corrupted checkpoints
                continue
        return results

    # ------------------------------------------------------------------
    # Mark completed
    # ------------------------------------------------------------------
    def mark_completed(self, checkpoint_id: str) -> None:
        """Mark a checkpoint as completed."""
        raw = self._load_raw(checkpoint_id)
        if raw is None:
            return

        raw["status"] = "completed"
        raw["updated_at"] = _now_iso()
        path = self._dir / f"{checkpoint_id}.json"
        self._atomic_write(path, json.dumps(raw, ensure_ascii=False, indent=2))

    # ------------------------------------------------------------------
    # Delete
    # ------------------------------------------------------------------
    def delete(self, checkpoint_id: str) -> None:
        """Delete a checkpoint file."""
        path = self._dir / f"{checkpoint_id}.json"
        if path.exists():
            path.unlink()

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------
    def cleanup(self, max_age_days: int = 7) -> int:
        """Delete old completed checkpoints.

        Returns:
            Number of checkpoints deleted.
        """
        deleted = 0
        now = datetime.now(tz=timezone.utc)
        for path in sorted(self._dir.glob("cp_*.json")):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if raw.get("status") != "completed":
                    continue
                updated = datetime.fromisoformat(raw.get("updated_at", ""))
                if (now - updated).days >= max_age_days:
                    path.unlink()
                    deleted += 1
            except Exception:
                continue
        return deleted

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _load_raw(self, checkpoint_id: str) -> dict[str, Any] | None:
        """Load raw checkpoint JSON without deserializing Pydantic models."""
        path = self._dir / f"{checkpoint_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    def _atomic_write(self, path: Path, data: str) -> None:
        """Write data to a file atomically (write tmp, then rename)."""
        tmp_path = path.with_suffix(".tmp")
        tmp_path.write_text(data, encoding="utf-8")
        os.replace(str(tmp_path), str(path))

    def _update_progress(
        self, progress: dict[str, Any], state: dict, node_name: str
    ) -> dict[str, Any]:
        """Update progress counters from the current state."""
        images: list = state.get("images", [])
        strategies: dict = state.get("strategies", {})
        descriptions: dict = state.get("descriptions", {})
        arbitration_results: dict = state.get("arbitration_results", {})
        processed_images: list = state.get("processed_images", [])

        # Count L2 per model
        l2_model_a = 0
        l2_model_b = 0
        for img_id, model_descs in descriptions.items():
            if isinstance(model_descs, dict):
                model_names = list(model_descs.keys())
                if len(model_names) >= 1:
                    l2_model_a += 1
                if len(model_names) >= 2:
                    l2_model_b += 1

        progress.update({
            "last_completed_node": node_name,
            "current_node": node_name,
            "total_images": len(images),
            "completed_images_l1": len(strategies),
            "completed_images_l2_model_a": l2_model_a,
            "completed_images_l2_model_b": l2_model_b,
            "completed_images_l3": len(arbitration_results),
        })

        return progress


def _now_iso() -> str:
    """Return current UTC time in ISO format."""
    return datetime.now(tz=timezone.utc).isoformat()
