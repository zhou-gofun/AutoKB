"""Layer 1: Parse Strategy Generator (Meta-Prompt AI).

Analyzes an image and its OCR context to generate a specialized parsing strategy
that will guide Layer 2's description generation.
"""

from __future__ import annotations

import base64
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from autokb.config import settings
from autokb.models.schemas import ParseStrategy

META_SYSTEM_PROMPT = """你是一位专业的文档解析策略专家。你的任务是分析一张图片，判断其类型，
并生成针对性的解析策略（包含专用Prompt、焦点区域、校验规则）。

你的输出将被另一个AI使用来描述这张图片，所以策略必须精确且可执行。"""

META_USER_PROMPT = """请分析以下图片，生成专用的解析策略。

【图片上下文（来自OCR或周围文本）】
{context_text}

【要求】
1. 判断图片类型（支持：data_chart/flow_diagram/table_screenshot/schematic/photo/
   formula_code/ui_screenshot/gel_electrophoresis/pathway/microscopy/other）
2. 判断所属领域（如：生物学、医学、化学、经济学、工程学等）
3. 生成专用的解析策略：
   - focus_areas: 这类图片必须关注的关键区域（3-5个）
   - critical_details: 必须精确提取的细节（2-4个）
   - potential_pitfalls: 常见的描述错误（2-3个）
   - output_structure: 建议的输出结构描述
4. 生成校验规则：描述完成后用于检查质量的规则（2-3条）
5. 生成 custom_prompt：一段完整的中文提示词，可直接交给另一个AI使用来描述这张图片。
   这段提示词应该包含类型特定的详细指令。

【重要】
- 策略必须基于图片实际内容生成，不要使用通用模板
- custom_prompt 应该是自包含的，包含所有必要的上下文和约束
- 对于专业图片（如凝胶电泳、通路图），prompt中要包含领域专业知识提醒"""


def _encode_image(image_source: str) -> tuple[str, str]:
    """Encode an image for multimodal model input.

    Args:
        image_source: URL or local file path.

    Returns:
        Tuple of (media_type, data) for base64, or (url_type, url) for URLs.
    """
    path = Path(image_source)
    if path.exists():
        suffix = path.suffix.lower()
        media_type = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }.get(suffix, "image/png")
        data = base64.b64encode(path.read_bytes()).decode("utf-8")
        return media_type, data

    # URL — return as-is, the model will fetch it
    return "url", image_source


def _build_image_content(image_source: str) -> dict:
    """Build image content block for HumanMessage."""
    media_type, data = _encode_image(image_source)

    if media_type == "url":
        return {
            "type": "image_url",
            "image_url": {"url": data},
        }
    else:
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{media_type};base64,{data}"},
        }


class StrategyGenerator:
    """Layer 1: Generate parsing strategy for an image."""

    def __init__(self) -> None:
        self._llm = ChatOpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            temperature=0.1,
            max_tokens=2000,
        ).with_structured_output(ParseStrategy)

    def generate(self, image_source: str, context_text: str = "") -> ParseStrategy:
        """Generate a parsing strategy for the given image.

        Args:
            image_source: URL or local file path to the image.
            context_text: Surrounding OCR text or markdown context.

        Returns:
            ParseStrategy with image type, domain, and custom prompt.
        """
        image_content = _build_image_content(image_source)

        messages = [
            SystemMessage(content=META_SYSTEM_PROMPT),
            HumanMessage(
                content=[
                    image_content,
                    {
                        "type": "text",
                        "text": META_USER_PROMPT.format(
                            context_text=context_text or "[无上下文文本]"
                        ),
                    },
                ]
            ),
        ]

        result = self._llm.invoke(messages)
        return ParseStrategy.model_validate(result)
