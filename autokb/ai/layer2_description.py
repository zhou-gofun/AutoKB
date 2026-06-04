"""Layer 2: Description Generator (Execution AI).

Generates structured image descriptions using multiple models in parallel.
Each model receives the custom prompt from Layer 1.
"""

from __future__ import annotations

import base64
import concurrent.futures
from pathlib import Path
from typing import Any

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI

from autokb.config import settings
from autokb.models.schemas import ImageDescription, ParseStrategy

DESCRIPTION_PROMPT_TEMPLATE = """{custom_prompt}

【严格规则】
1. 只描述图片中可见的内容，不要推测实验目的或隐藏信息
2. 不确定的地方标注 [不确定]
3. 数值无法辨认标注 [无法识别]
4. 保持客观，不要加入主观评价

【输出要求】
请输出结构化的图片描述，包含：
- description: 主要描述内容（详细、完整）
- key_data: 提取的关键数据点列表
- labels: 图片中的标签、标注文字
- summary: 一句话概括图片内容
- uncertain_items: 不确定或需要人工确认的内容"""


def _encode_image(image_source: str) -> tuple[str, str]:
    """Encode an image for multimodal model input."""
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
    return "url", image_source


def _build_image_content(image_source: str) -> dict:
    """Build image content block for HumanMessage."""
    media_type, data = _encode_image(image_source)
    if media_type == "url":
        return {"type": "image_url", "image_url": {"url": data}}
    return {"type": "image_url", "image_url": {"url": f"data:{media_type};base64,{data}"}}


class DescriptionGenerator:
    """Layer 2: Generate image descriptions using multiple models in parallel."""

    def __init__(self) -> None:
        # Initialize multiple model clients
        self._models: dict[str, dict[str, Any]] = {}

        # Primary model (OpenAI/GPT-4o)
        if settings.openai_api_key:
            self._models["openai"] = {
                "client": ChatOpenAI(
                    api_key=settings.openai_api_key,
                    base_url=settings.openai_base_url,
                    model=settings.openai_model,
                    temperature=0.1,
                    max_tokens=2000,
                ),
                "name": "openai",
            }

        # Qwen model (通义千问)
        if settings.qwen_api_key:
            self._models["qwen"] = {
                "client": ChatOpenAI(
                    api_key=settings.qwen_api_key,
                    base_url=settings.qwen_base_url,
                    model=settings.qwen_model,
                    temperature=0.1,
                    max_tokens=2000,
                ),
                "name": "qwen",
            }

        # DeepSeek model
        if settings.deepseek_api_key:
            self._models["deepseek"] = {
                "client": ChatOpenAI(
                    api_key=settings.deepseek_api_key,
                    base_url=settings.deepseek_base_url,
                    model=settings.deepseek_model,
                    temperature=0.1,
                    max_tokens=2000,
                ),
                "name": "deepseek",
            }

        # Ensure at least one model is available
        if not self._models:
            raise ValueError("No LLM API configured. Please set at least one API key.")

    def _describe_single(
        self,
        model_name: str,
        image_source: str,
        strategy: ParseStrategy,
    ) -> ImageDescription:
        """Generate description using a single model."""
        model_info = self._models[model_name]
        client: ChatOpenAI = model_info["client"]

        image_content = _build_image_content(image_source)
        prompt_text = DESCRIPTION_PROMPT_TEMPLATE.format(
            custom_prompt=strategy.custom_prompt
        )

        messages = [
            HumanMessage(
                content=[
                    image_content,
                    {"type": "text", "text": prompt_text},
                ]
            )
        ]

        response = client.invoke(messages)
        raw_text = response.content

        # Parse the structured response
        return _parse_description_response(raw_text)

    def generate(
        self,
        image_source: str,
        strategy: ParseStrategy,
        max_workers: int | None = None,
    ) -> dict[str, ImageDescription]:
        """Generate descriptions from multiple models in parallel.

        Args:
            image_source: URL or local file path to the image.
            strategy: Parse strategy from Layer 1.
            max_workers: Number of parallel workers (defaults to settings.parallel_models).

        Returns:
            Dict mapping model name -> ImageDescription.
        """
        workers = max_workers or settings.parallel_models
        available_models = list(self._models.keys())[:workers]

        if not available_models:
            raise ValueError("No models available for description generation")

        results: dict[str, ImageDescription] = {}

        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(
                    self._describe_single, model_name, image_source, strategy
                ): model_name
                for model_name in available_models
            }

            for future in concurrent.futures.as_completed(futures):
                model_name = futures[future]
                try:
                    results[model_name] = future.result()
                except Exception as e:
                    # Record error as a description
                    results[model_name] = ImageDescription(
                        description=f"[ERROR: {e}]",
                        raw_response=f"Error: {e}",
                    )

        return results


def _parse_description_response(raw_text: str) -> ImageDescription:
    """Parse raw model response into structured ImageDescription."""
    if isinstance(raw_text, str):
        raw_text = raw_text.strip()
    else:
        raw_text = str(raw_text)

    # Try to parse as JSON if the model returned structured output
    import json

    try:
        if raw_text.startswith("{") and raw_text.endswith("}"):
            data = json.loads(raw_text)
            return ImageDescription(
                description=data.get("description", raw_text),
                key_data=data.get("key_data", []),
                labels=data.get("labels", []),
                summary=data.get("summary", ""),
                uncertain_items=data.get("uncertain_items", []),
                raw_response=raw_text,
            )
    except json.JSONDecodeError:
        pass

    # Parse text format: look for section markers
    description = ""
    key_data: list[str] = []
    labels: list[str] = []
    summary = ""
    uncertain_items: list[str] = []

    lines = raw_text.split("\n")
    current_section = "description"

    for line in lines:
        line = line.strip()
        if not line:
            continue

        if "description:" in line.lower() or "主要描述" in line:
            current_section = "description"
            description += line.split(":", 1)[-1].strip() + "\n"
        elif "key_data:" in line.lower() or "关键数据" in line:
            current_section = "key_data"
            parts = line.split(":", 1)[-1].strip()
            key_data.extend([p.strip() for p in parts.split(",") if p.strip()])
        elif "labels:" in line.lower() or "标签" in line:
            current_section = "labels"
            parts = line.split(":", 1)[-1].strip()
            labels.extend([p.strip() for p in parts.split(",") if p.strip()])
        elif "summary:" in line.lower() or "概括" in line:
            current_section = "summary"
            summary = line.split(":", 1)[-1].strip()
        elif "uncertain:" in line.lower() or "不确定" in line:
            current_section = "uncertain"
            parts = line.split(":", 1)[-1].strip()
            uncertain_items.extend([p.strip() for p in parts.split(",") if p.strip()])
        else:
            # Add to current section
            if current_section == "description":
                description += line + "\n"
            elif current_section == "key_data":
                if line.startswith("-"):
                    key_data.append(line[1:].strip())
                else:
                    key_data.extend([p.strip() for p in line.split(",") if p.strip()])
            elif current_section == "labels":
                if line.startswith("-"):
                    labels.append(line[1:].strip())
            elif current_section == "uncertain":
                if line.startswith("-"):
                    uncertain_items.append(line[1:].strip())

    # If no structured parsing worked, use whole text as description
    if not description and raw_text:
        description = raw_text

    return ImageDescription(
        description=description.strip(),
        key_data=key_data,
        labels=labels,
        summary=summary,
        uncertain_items=uncertain_items,
        raw_response=raw_text,
    )