"""Markdown parser: extract images, context, and build enhanced chunks."""

from __future__ import annotations

import re
import hashlib
from pathlib import Path

from autokb.config import settings
from autokb.models.schemas import ImageInfo


# Match ![alt](url) — non-greedy, handles spaces in alt text
IMAGE_PATTERN = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")

# Match markdown headings
HEADING_PATTERN = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def extract_images(markdown: str) -> list[ImageInfo]:
    """Extract all images from markdown with their surrounding context.

    Returns a list of ImageInfo objects with image metadata and context text.
    """
    images: list[ImageInfo] = []
    window = settings.image_context_window

    for i, match in enumerate(IMAGE_PATTERN.finditer(markdown)):
        alt_text = match.group(1).strip()
        url = match.group(2).strip()
        pos = match.start()

        # Extract surrounding context
        ctx_start = max(0, pos - window)
        ctx_end = min(len(markdown), match.end() + window)
        context_before = markdown[ctx_start:pos].strip()
        context_after = markdown[match.end():ctx_end].strip()

        # Determine if local file
        is_local = _is_local_path(url)
        local_path = _resolve_local_path(url) if is_local else None

        # Generate stable image ID
        image_id = _make_image_id(url, i)

        images.append(
            ImageInfo(
                image_id=image_id,
                url=url,
                alt_text=alt_text,
                context_before=context_before,
                context_after=context_after,
                position=pos,
                local_path=str(local_path) if local_path else None,
                is_local=is_local,
            )
        )

    return images


def build_enhanced_markdown(
    markdown: str,
    arbitration_results: dict[str, dict],
) -> str:
    """Insert image descriptions into markdown at the original image positions.

    Args:
        markdown: Original markdown text.
        arbitration_results: Mapping of image_id -> {"final_description": str, "confidence": float, ...}.

    Returns:
        Enhanced markdown with image description blocks inserted.
    """
    images = extract_images(markdown)
    if not images:
        return markdown

    # Process from end to start to preserve positions
    result = markdown
    for img in reversed(images):
        arbitration = arbitration_results.get(img.image_id)
        if not arbitration:
            continue

        description = arbitration.get("final_description", "")
        confidence = arbitration.get("confidence", 0.0)
        key_data = arbitration.get("key_data", [])

        replacement = _build_image_block(img, description, confidence, key_data)

        original = f"![{img.alt_text}]({img.url})"
        # Use regex for the replacement to handle the exact match
        pattern = re.escape(f"![{img.alt_text}]") + r"\(" + re.escape(img.url) + r"\)"
        result = re.sub(pattern, replacement, result, count=1)

    return result


def split_to_chunks(
    enhanced_markdown: str,
    source: str = "",
    chunk_size: int | None = None,
    chunk_overlap: int | None = None,
) -> list[dict]:
    """Split enhanced markdown into chunks for vectorization.

    Uses heading-based splitting first, then falls back to size-based splitting
    for chunks that exceed chunk_size.

    Returns list of dicts with 'content' and 'metadata' keys.
    """
    from langchain.text_splitter import RecursiveCharacterTextSplitter

    cs = chunk_size or settings.chunk_size
    co = chunk_overlap or settings.chunk_overlap

    # First try heading-based split
    sections = _split_by_headings(enhanced_markdown)

    # Further split oversized sections
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=cs,
        chunk_overlap=co,
        separators=["\n\n", "\n", "。", ".", " ", ""],
        length_function=len,
    )

    chunks = []
    for section in sections:
        if len(section["content"]) <= cs:
            chunks.append(section)
        else:
            sub_texts = splitter.split_text(section["content"])
            for j, text in enumerate(sub_texts):
                chunks.append(
                    {
                        "content": text,
                        "metadata": {
                            **section["metadata"],
                            "sub_chunk": j,
                        },
                    }
                )

    # Add source and chunk IDs
    for i, chunk in enumerate(chunks):
        chunk["metadata"]["source"] = source
        chunk["metadata"]["chunk_index"] = i
        chunk_id = hashlib.md5(
            f"{source}:{i}:{chunk['content'][:100]}".encode()
        ).hexdigest()[:16]
        chunk["metadata"]["chunk_id"] = chunk_id

    return chunks


def _is_local_path(url: str) -> bool:
    """Check if URL is a local file path."""
    if url.startswith(("http://", "https://", "ftp://")):
        return False
    return True


def _resolve_local_path(url: str) -> Path | None:
    """Resolve a potentially relative local path."""
    path = Path(url)
    if path.is_absolute() and path.exists():
        return path
    # Try relative to images_dir
    from autokb.config import resolve_path

    images_dir = resolve_path(settings.images_dir)
    candidate = images_dir / url
    if candidate.exists():
        return candidate
    # Try as-is relative to cwd
    if path.exists():
        return path.resolve()
    return None


def _make_image_id(url: str, index: int) -> str:
    """Generate a stable image ID from URL and index."""
    digest = hashlib.md5(url.encode()).hexdigest()[:8]
    return f"img_{index:03d}_{digest}"


def _build_image_block(
    img: ImageInfo,
    description: str,
    confidence: float,
    key_data: list[str],
) -> str:
    """Build the enhanced image block to replace the original image tag."""
    lines = [
        f"![{img.alt_text}]({img.url})",
        "",
        f"<!-- IMAGE_META: id={img.image_id} url={img.url} confidence={confidence:.2f} -->",
        f"图片描述: {description}",
    ]
    if key_data:
        lines.append(f"关键数据: {', '.join(key_data)}")
    lines.append("<!-- IMAGE_META_END -->")
    return "\n".join(lines)


def _split_by_headings(markdown: str) -> list[dict]:
    """Split markdown by headings, preserving heading hierarchy in metadata."""
    sections: list[dict] = []
    current_lines: list[str] = []
    current_headings: dict[int, str] = {}

    for line in markdown.split("\n"):
        heading_match = re.match(r"^(#{1,6})\s+(.+)$", line)
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()

            # Save previous section if non-empty
            content = "\n".join(current_lines).strip()
            if content:
                sections.append(
                    {
                        "content": content,
                        "metadata": {
                            "headings": dict(current_headings),
                        },
                    }
                )
                current_lines = []

            # Update heading hierarchy — remove deeper levels and set current
            current_headings = {k: v for k, v in current_headings.items() if k < level}
            current_headings[level] = title
            current_lines.append(line)
        else:
            current_lines.append(line)

    # Don't forget the last section
    content = "\n".join(current_lines).strip()
    if content:
        sections.append(
            {
                "content": content,
                "metadata": {
                    "headings": dict(current_headings),
                },
            }
        )

    return sections
