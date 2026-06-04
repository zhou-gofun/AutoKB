"""Tests for markdown parser."""

import pytest

from autokb.parser.markdown_parser import (
    extract_images,
    split_to_chunks,
    build_enhanced_markdown,
)


SAMPLE_MD = """# Test Document

## Section 1

Some text before image.

![图1: 测试图片](https://example.com/test.png)

Some text after image.

## Section 2

Another section with a local image:

![架构图](./images/arch.png)

End of document.
"""


class TestExtractImages:
    def test_finds_all_images(self):
        images = extract_images(SAMPLE_MD)
        assert len(images) == 2

    def test_extracts_url(self):
        images = extract_images(SAMPLE_MD)
        assert images[0].url == "https://example.com/test.png"
        assert images[1].url == "./images/arch.png"

    def test_extracts_alt_text(self):
        images = extract_images(SAMPLE_MD)
        assert images[0].alt_text == "图1: 测试图片"
        assert images[1].alt_text == "架构图"

    def test_detects_local_vs_remote(self):
        images = extract_images(SAMPLE_MD)
        assert images[0].is_local is False
        assert images[1].is_local is True

    def test_generates_image_ids(self):
        images = extract_images(SAMPLE_MD)
        assert all(img.image_id.startswith("img_") for img in images)

    def test_extracts_context(self):
        images = extract_images(SAMPLE_MD)
        assert "before image" in images[0].context_before
        assert "after image" in images[0].context_after

    def test_empty_markdown(self):
        images = extract_images("")
        assert images == []

    def test_no_images(self):
        images = extract_images("Just text, no images.")
        assert images == []


class TestBuildEnhancedMarkdown:
    def test_inserts_description(self):
        images = extract_images(SAMPLE_MD)
        img_id = images[0].image_id

        results = {
            img_id: {
                "final_description": "这是一张测试图片，显示了数据趋势。",
                "confidence": 0.9,
                "key_data": ["100", "200"],
            }
        }

        enhanced = build_enhanced_markdown(SAMPLE_MD, results)
        assert "图片描述: 这是一张测试图片" in enhanced
        assert "关键数据: 100, 200" in enhanced
        assert "IMAGE_META" in enhanced

    def test_no_results(self):
        enhanced = build_enhanced_markdown(SAMPLE_MD, {})
        assert enhanced == SAMPLE_MD


class TestSplitToChunks:
    def test_creates_chunks(self):
        chunks = split_to_chunks(SAMPLE_MD, source="test.md")
        assert len(chunks) > 0

    def test_chunks_have_metadata(self):
        chunks = split_to_chunks(SAMPLE_MD, source="test.md")
        for chunk in chunks:
            assert "content" in chunk
            assert "metadata" in chunk
            assert chunk["metadata"]["source"] == "test.md"
            assert "chunk_id" in chunk["metadata"]

    def test_empty_markdown(self):
        chunks = split_to_chunks("", source="test.md")
        assert chunks == []
