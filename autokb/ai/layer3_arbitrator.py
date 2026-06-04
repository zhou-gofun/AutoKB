"""Layer 3: Consensus Arbitrator.

Compares outputs from multiple Layer 2 models and produces a final
consensus description with confidence scoring.
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from autokb.config import settings
from autokb.models.schemas import ArbitrationResult, ImageDescription, ParseStrategy

ARBITRATOR_SYSTEM_PROMPT = """你是一位严谨的内容仲裁专家。你的任务是比较多个AI模型对同一张图片的描述，
找出一致点和矛盾点，然后输出最终确认的描述版本。

你必须：
1. 逐字段对比不同模型的输出
2. 对于矛盾点，基于逻辑和常识判断哪个更可能正确
3. 给出整体置信度（0-1）
4. 标记是否需要人工复核"""

ARBITRATOR_USER_PROMPT = """请仲裁以下多个模型对图片的描述。

【图片类型】{image_type}
【领域】{domain}
【校验规则】
{validation_rules}

【模型输出】
{model_outputs}

【任务】
1. 找出所有模型一致认同的事实（agreed_facts）
2. 找出模型间存在矛盾的点（disputed_items），并给出解决建议
3. 输出整合后的最终描述（final_description）
4. 给出整体置信度（confidence，0-1）
5. 判断是否需要人工复核（needs_human_review）

【输出要求】
输出结构化的JSON结果。"""


class Arbitrator:
    """Layer 3: Arbitrate between multiple model outputs."""

    def __init__(self) -> None:
        self._llm = ChatOpenAI(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            temperature=0.0,
            max_tokens=2000,
        ).with_structured_output(ArbitrationResult)

    def arbitrate(
        self,
        strategy: ParseStrategy,
        descriptions: dict[str, ImageDescription],
    ) -> ArbitrationResult:
        """Arbitrate between multiple model descriptions.

        Args:
            strategy: The Layer 1 parse strategy (contains image type, validation rules).
            descriptions: Dict mapping model name -> ImageDescription from Layer 2.

        Returns:
            ArbitrationResult with final description and confidence.
        """
        # Format model outputs for the prompt
        model_outputs_text = self._format_model_outputs(descriptions)
        validation_rules_text = "\n".join(
            f"- {rule}" for rule in strategy.validation_rules
        ) if strategy.validation_rules else "无特定校验规则"

        prompt = ARBITRATOR_USER_PROMPT.format(
            image_type=strategy.image_type.value,
            domain=strategy.domain_hint,
            validation_rules=validation_rules_text,
            model_outputs=model_outputs_text,
        )

        messages = [
            SystemMessage(content=ARBITRATOR_SYSTEM_PROMPT),
            HumanMessage(content=prompt),
        ]

        result = self._llm.invoke(messages)
        return ArbitrationResult.model_validate(result)

    def _format_model_outputs(
        self, descriptions: dict[str, ImageDescription]
    ) -> str:
        """Format multiple model outputs into readable text."""
        sections = []
        for model_name, desc in descriptions.items():
            section = f"【模型: {model_name}】\n"
            section += f"描述: {desc.description}\n"
            if desc.key_data:
                section += f"关键数据: {', '.join(desc.key_data)}\n"
            if desc.summary:
                section += f"概括: {desc.summary}\n"
            if desc.uncertain_items:
                section += f"不确定项: {', '.join(desc.uncertain_items)}\n"
            sections.append(section)
        return "\n---\n".join(sections)


def quick_arbitrate(
    descriptions: dict[str, ImageDescription],
    strategy: ParseStrategy,
) -> ArbitrationResult:
    """Quick arbitration without LLM call — for simple cases or fallback.

    This uses simple voting logic: if models mostly agree, use the longest
    description; otherwise, mark for human review.
    """
    if not descriptions:
        return ArbitrationResult(
            consensus_analysis={"agreed_facts": [], "disputed_items": []},
            final_description="[无模型输出]",
            confidence=0.0,
            needs_human_review=True,
            review_reason="没有可用的模型输出",
        )

    if len(descriptions) == 1:
        # Only one model — use it directly
        desc = list(descriptions.values())[0]
        return ArbitrationResult(
            consensus_analysis={"agreed_facts": [desc.description[:100]], "disputed_items": []},
            final_description=desc.description,
            confidence=0.7,
            needs_human_review=False,
            key_data=desc.key_data,
        )

    # Multiple models — simple merge
    all_descriptions = [d.description for d in descriptions.values()]
    all_key_data = []
    for d in descriptions.values():
        all_key_data.extend(d.key_data)

    # Use the longest description as final
    longest = max(all_descriptions, key=len)

    # Check for significant disagreement (very different lengths or content)
    lengths = [len(d) for d in all_descriptions]
    avg_len = sum(lengths) / len(lengths)
    variance = sum((l - avg_len) ** 2 for l in lengths) / len(lengths)

    needs_review = variance > (avg_len * 0.5)  # High variance in output lengths

    return ArbitrationResult(
        consensus_analysis={
            "agreed_facts": ["多个模型输出生成"],
            "disputed_items": [],
        },
        final_description=longest,
        confidence=0.6 if needs_review else 0.8,
        needs_human_review=needs_review,
        review_reason="模型输出差异较大，建议人工复核" if needs_review else None,
        key_data=list(set(all_key_data)),
    )
