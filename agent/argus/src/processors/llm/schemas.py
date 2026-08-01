"""供结构化输出使用的 JSON Schema（手工裁剪，兼容 strict / json_schema 模式）。"""
from __future__ import annotations

CATEGORIES = [
    "GPU/Kernel Optimization",
    "Distributed Training",
    "Inference/Serving",
    "K8s Scheduling",
    "Collective Communication",
    "Storage/Memory",
    "Other",
]

# 合并打分 + 结构化提炼为一次调用的 schema（请求数减半）
COMBINED_SCHEMA = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},
        "reason": {"type": "string"},
        "title": {"type": "string"},
        "category": {"type": "string", "enum": CATEGORIES},
        "one_sentence_takeaway": {"type": "string"},
        "key_innovations": {"type": "array", "items": {"type": "string"}},
        "infra_impact": {"type": "string"},
    },
    "required": [
        "score", "reason", "title", "category",
        "one_sentence_takeaway", "key_innovations", "infra_impact",
    ],
    "additionalProperties": False,
}

# 考古选文：从候选旧文列表中选出若干篇（url 必须原样复制自候选，代码侧再校验）
ARCHAEOLOGY_SCHEMA = {
    "type": "object",
    "properties": {
        "picks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["url", "reason"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["picks"],
    "additionalProperties": False,
}
