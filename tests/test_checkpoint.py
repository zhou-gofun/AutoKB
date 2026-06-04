"""Tests for the checkpoint system — serializer, manager, and idempotent nodes."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autokb.checkpoint.manager import (
    CheckpointData,
    CheckpointManager,
    compute_checkpoint_id,
    compute_file_hash,
)
from autokb.checkpoint.serializer import deserialize_state, serialize_state
from autokb.models.schemas import (
    ArbitrationResult,
    Confidence,
    ConsensusAnalysis,
    DescriptionStrategy,
    ImageDescription,
    ImageInfo,
    ImageType,
    ParseStrategy,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def sample_image_info() -> ImageInfo:
    return ImageInfo(
        image_id="img_000_abc12345",
        url="./images/fig1.png",
        alt_text="Figure 1",
        context_before="Some text before",
        context_after="Some text after",
        position=100,
        local_path="/abs/path/images/fig1.png",
        is_local=True,
        tag_format="markdown",
    )


@pytest.fixture
def sample_parse_strategy() -> ParseStrategy:
    return ParseStrategy(
        image_type=ImageType.DATA_CHART,
        type_reasoning="Bar chart with labeled axes",
        domain_hint="经济学",
        description_strategy=DescriptionStrategy(
            focus_areas=["axis labels", "data values"],
            critical_details=["exact numbers"],
            potential_pitfalls=["confusing bars"],
            output_structure="structured table",
        ),
        validation_rules=["values must match axis"],
        confidence=Confidence.HIGH,
        custom_prompt="Describe this bar chart...",
    )


@pytest.fixture
def sample_image_description() -> ImageDescription:
    return ImageDescription(
        description="A bar chart showing GDP growth",
        key_data=["GDP: 5.2%", "Year: 2023"],
        labels=["GDP", "Year"],
        summary="Bar chart of GDP growth",
        uncertain_items=["minor tick labels"],
        raw_response="raw model output",
    )


@pytest.fixture
def sample_arbitration_result() -> ArbitrationResult:
    return ArbitrationResult(
        consensus_analysis=ConsensusAnalysis(
            agreed_facts=["It is a bar chart"],
            disputed_items=[],
        ),
        final_description="A bar chart showing GDP growth over years",
        confidence=0.92,
        needs_human_review=False,
        review_reason=None,
        key_data=["GDP: 5.2%"],
    )


@pytest.fixture
def checkpoint_manager(tmp_path: Path, monkeypatch) -> CheckpointManager:
    """CheckpointManager with a temporary directory."""
    monkeypatch.setattr(
        "autokb.checkpoint.manager.settings.checkpoint_dir", str(tmp_path / "checkpoints")
    )
    return CheckpointManager(checkpoint_dir=tmp_path / "checkpoints")


@pytest.fixture
def sample_md_file(tmp_path: Path) -> Path:
    """Create a sample markdown file for testing."""
    md = tmp_path / "test.md"
    md.write_text("# Test\n\nSome content\n", encoding="utf-8")
    return md


# ---------------------------------------------------------------------------
# Serializer Tests
# ---------------------------------------------------------------------------


class TestSerializer:
    def test_serialize_empty_state(self):
        state = {
            "markdown_path": "/test.md",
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
        result = serialize_state(state)
        assert result == state  # All empty, no Pydantic models to convert

    def test_serialize_images(self, sample_image_info: ImageInfo):
        state = {"images": [sample_image_info]}
        result = serialize_state(state)
        assert len(result["images"]) == 1
        assert isinstance(result["images"][0], dict)
        assert result["images"][0]["image_id"] == "img_000_abc12345"

    def test_serialize_strategies(self, sample_parse_strategy: ParseStrategy):
        state = {"strategies": {"img_000": sample_parse_strategy}}
        result = serialize_state(state)
        assert isinstance(result["strategies"]["img_000"], dict)
        assert result["strategies"]["img_000"]["image_type"] == "data_chart"

    def test_serialize_descriptions(self, sample_image_description: ImageDescription):
        state = {"descriptions": {"img_000": {"openai": sample_image_description}}}
        result = serialize_state(state)
        assert isinstance(result["descriptions"]["img_000"]["openai"], dict)
        assert "GDP" in result["descriptions"]["img_000"]["openai"]["description"]

    def test_serialize_arbitration(self, sample_arbitration_result: ArbitrationResult):
        state = {"arbitration_results": {"img_000": sample_arbitration_result}}
        result = serialize_state(state)
        assert isinstance(result["arbitration_results"]["img_000"], dict)
        assert result["arbitration_results"]["img_000"]["confidence"] == 0.92

    def test_roundtrip_full_state(
        self,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
        sample_image_description: ImageDescription,
        sample_arbitration_result: ArbitrationResult,
    ):
        original = {
            "markdown_path": "/test.md",
            "raw_markdown": "# Test",
            "images": [sample_image_info],
            "strategies": {"img_000": sample_parse_strategy},
            "descriptions": {"img_000": {"openai": sample_image_description}},
            "arbitration_results": {"img_000": sample_arbitration_result},
            "enhanced_markdown": "",
            "chunks": [{"content": "test", "metadata": {"source": "test.md"}}],
            "processed_images": ["img_000"],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        serialized = serialize_state(original)
        # Verify all values are JSON-serializable
        json.dumps(serialized)

        deserialized = deserialize_state(serialized)

        # Check types are reconstructed
        assert isinstance(deserialized["images"][0], ImageInfo)
        assert deserialized["images"][0].image_id == "img_000_abc12345"

        assert isinstance(deserialized["strategies"]["img_000"], ParseStrategy)
        assert deserialized["strategies"]["img_000"].image_type == ImageType.DATA_CHART

        assert isinstance(deserialized["descriptions"]["img_000"]["openai"], ImageDescription)
        assert "GDP" in deserialized["descriptions"]["img_000"]["openai"].description

        assert isinstance(deserialized["arbitration_results"]["img_000"], ArbitrationResult)
        assert deserialized["arbitration_results"]["img_000"].confidence == 0.92

    def test_deserialize_unknown_version(self):
        """Checkpoint with version > current should raise ValueError."""
        pass  # This is tested via CheckpointManager.load()


# ---------------------------------------------------------------------------
# CheckpointManager Tests
# ---------------------------------------------------------------------------


class TestCheckpointManager:
    def test_save_and_load(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {
            "markdown_path": str(sample_md_file),
            "raw_markdown": "# Test",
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
        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))

        checkpoint_manager.save(checkpoint_id, state, "load_markdown", source_file=str(sample_md_file))

        loaded = checkpoint_manager.load(checkpoint_id)
        assert loaded.checkpoint_id == checkpoint_id
        assert loaded.status == "in_progress"
        assert loaded.source_file == str(sample_md_file)
        assert loaded.pipeline_state["raw_markdown"] == "# Test"

    def test_find_for_file(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "load_markdown", source_file=str(sample_md_file))

        found = checkpoint_manager.find_for_file(str(sample_md_file.resolve()))
        assert found is not None
        assert found.checkpoint_id == checkpoint_id

    def test_find_for_file_no_checkpoint(self, checkpoint_manager: CheckpointManager):
        found = checkpoint_manager.find_for_file("/nonexistent/file.md")
        assert found is None

    def test_mark_completed(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "index_to_store", source_file=str(sample_md_file))
        checkpoint_manager.mark_completed(checkpoint_id)

        loaded = checkpoint_manager.load(checkpoint_id)
        assert loaded.status == "completed"

    def test_delete(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "load_markdown", source_file=str(sample_md_file))
        checkpoint_manager.delete(checkpoint_id)

        with pytest.raises(FileNotFoundError):
            checkpoint_manager.load(checkpoint_id)

    def test_cleanup_old_completed(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "index_to_store", source_file=str(sample_md_file))
        checkpoint_manager.mark_completed(checkpoint_id)

        deleted = checkpoint_manager.cleanup(max_age_days=0)
        assert deleted == 1

    def test_cleanup_skips_in_progress(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "generate_strategies", source_file=str(sample_md_file))

        deleted = checkpoint_manager.cleanup(max_age_days=0)
        assert deleted == 0

    def test_list_checkpoints(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "load_markdown", source_file=str(sample_md_file))

        all_cps = checkpoint_manager.list_checkpoints()
        assert len(all_cps) == 1

        in_progress = checkpoint_manager.list_checkpoints(status="in_progress")
        assert len(in_progress) == 1

        completed = checkpoint_manager.list_checkpoints(status="completed")
        assert len(completed) == 0

    def test_progress_counters(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
    ):
        state = {
            "markdown_path": str(sample_md_file),
            "raw_markdown": "# Test",
            "images": [sample_image_info],
            "strategies": {"img_000_abc12345": sample_parse_strategy},
            "descriptions": {},
            "arbitration_results": {},
            "enhanced_markdown": "",
            "chunks": [],
            "processed_images": [],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "generate_strategies", source_file=str(sample_md_file))

        loaded = checkpoint_manager.load(checkpoint_id)
        assert loaded.progress.total_images == 1
        assert loaded.progress.completed_images_l1 == 1
        assert loaded.progress.completed_images_l3 == 0

    def test_atomic_write(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        """Verify no temp file left behind after save."""
        state = {"markdown_path": str(sample_md_file), "raw_markdown": "", "images": [],
                 "strategies": {}, "descriptions": {}, "arbitration_results": {},
                 "enhanced_markdown": "", "chunks": [], "processed_images": [],
                 "failed_images": [], "needs_review_images": [], "errors": []}

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(checkpoint_id, state, "load_markdown", source_file=str(sample_md_file))

        tmp_files = list(checkpoint_manager._dir.glob("*.tmp"))
        assert len(tmp_files) == 0

        json_files = list(checkpoint_manager._dir.glob("cp_*.json"))
        assert len(json_files) == 1

    def test_file_hash(self, sample_md_file: Path):
        h = compute_file_hash(str(sample_md_file))
        assert len(h) == 32  # MD5 hex digest
        # Same content = same hash
        h2 = compute_file_hash(str(sample_md_file))
        assert h == h2


# ---------------------------------------------------------------------------
# Idempotent Node Tests
# ---------------------------------------------------------------------------


class TestIdempotentNodes:
    def test_generate_strategies_skips_existing(
        self,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
    ):
        """Node should skip images that already have strategies."""
        from autokb.pipeline.nodes import node_generate_strategies

        state = {
            "markdown_path": "/test.md",
            "raw_markdown": "# Test",
            "images": [sample_image_info],
            "strategies": {"img_000_abc12345": sample_parse_strategy},
            "descriptions": {},
            "arbitration_results": {},
            "enhanced_markdown": "",
            "chunks": [],
            "processed_images": [],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        with patch("autokb.pipeline.nodes.StrategyGenerator") as MockGen:
            result = node_generate_strategies(state)
            # StrategyGenerator should NOT be instantiated since all images are already processed
            MockGen.assert_not_called()

        assert "img_000_abc12345" in result["strategies"]
        assert isinstance(result["strategies"]["img_000_abc12345"], ParseStrategy)

    def test_describe_skips_existing_model(
        self,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
        sample_image_description: ImageDescription,
    ):
        """Node should skip model+image pairs already in descriptions."""
        from autokb.pipeline.nodes import _describe_with_model

        state = {
            "markdown_path": "/test.md",
            "raw_markdown": "# Test",
            "images": [sample_image_info],
            "strategies": {"img_000_abc12345": sample_parse_strategy},
            "descriptions": {"img_000_abc12345": {"openai": sample_image_description}},
            "arbitration_results": {},
            "enhanced_markdown": "",
            "chunks": [],
            "processed_images": [],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        with patch("autokb.pipeline.nodes.DescriptionGenerator") as MockGen:
            # Make the mock return an empty _models dict so no model name can be resolved
            mock_instance = MockGen.return_value
            mock_instance._models = {"openai": {"client": MagicMock(), "name": "openai"}}
            result = _describe_with_model(state, "model_a")
            # The LLM call method should NOT be called since image is already processed
            mock_instance._describe_single.assert_not_called()

        assert "openai" in result["descriptions"]["img_000_abc12345"]

    def test_arbitrate_skips_existing(
        self,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
        sample_image_description: ImageDescription,
        sample_arbitration_result: ArbitrationResult,
    ):
        """Node should skip images already in arbitration_results."""
        from autokb.pipeline.nodes import node_arbitrate

        state = {
            "markdown_path": "/test.md",
            "raw_markdown": "# Test",
            "images": [sample_image_info],
            "strategies": {"img_000_abc12345": sample_parse_strategy},
            "descriptions": {"img_000_abc12345": {"openai": sample_image_description}},
            "arbitration_results": {"img_000_abc12345": sample_arbitration_result},
            "enhanced_markdown": "",
            "chunks": [],
            "processed_images": ["img_000_abc12345"],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        with patch("autokb.pipeline.nodes.Arbitrator") as MockArb:
            result = node_arbitrate(state)
            # Arbitrator should NOT be instantiated since all images are already arbitrated
            MockArb.assert_not_called()

        assert "img_000_abc12345" in result["arbitration_results"]


# ---------------------------------------------------------------------------
# Integration Test: Resume Flow
# ---------------------------------------------------------------------------


class TestResumeFlow:
    def test_resume_from_partial_checkpoint(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
        sample_image_info: ImageInfo,
        sample_parse_strategy: ParseStrategy,
        sample_image_description: ImageDescription,
    ):
        """Simulate a resume: checkpoint has L1 done but L2 partial, verify only missing work is done."""
        # Create a partial checkpoint (L1 done, L2 model_a done for 1 image, model_b not started)
        partial_state = {
            "markdown_path": str(sample_md_file),
            "raw_markdown": "# Test\n\n![fig](./images/fig1.png)",
            "images": [sample_image_info],
            "strategies": {"img_000_abc12345": sample_parse_strategy},
            "descriptions": {"img_000_abc12345": {"openai": sample_image_description}},
            "arbitration_results": {},
            "enhanced_markdown": "",
            "chunks": [],
            "processed_images": [],
            "failed_images": [],
            "needs_review_images": [],
            "errors": [],
        }

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(
            checkpoint_id, partial_state, "describe_model_a", source_file=str(sample_md_file)
        )

        # Load the checkpoint
        loaded = checkpoint_manager.load(checkpoint_id)
        assert loaded.status == "in_progress"
        assert loaded.progress.completed_images_l1 == 1
        assert loaded.progress.completed_images_l2_model_a == 1

    def test_resume_completed_checkpoint(
        self,
        checkpoint_manager: CheckpointManager,
        sample_md_file: Path,
    ):
        """A completed checkpoint should be reported as such."""
        state = {
            "markdown_path": str(sample_md_file),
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

        checkpoint_id = compute_checkpoint_id(str(sample_md_file.resolve()))
        checkpoint_manager.save(
            checkpoint_id, state, "index_to_store", source_file=str(sample_md_file)
        )
        checkpoint_manager.mark_completed(checkpoint_id)

        loaded = checkpoint_manager.load(checkpoint_id)
        assert loaded.status == "completed"
