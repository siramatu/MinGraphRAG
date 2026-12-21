"""Gemini 呼び出し（埋め込み・抽出・応答生成）。外部 API に触れるのはこのファイルだけ。"""

import json
import logging
from typing import Dict, List

from . import config

# 応答に「思考の署名」が含まれるという SDK の警告は、本文（text）だけ使う分には無害なので抑える。
logging.getLogger("google_genai.types").setLevel(logging.ERROR)

_client = None


def _get_client():
    global _client
    if _client is None:
        if not config.GEMINI_API_KEY:
            raise RuntimeError("GEMINI_API_KEY が未設定です（.env を確認してください）")
        from google import genai
        _client = genai.Client(api_key=config.GEMINI_API_KEY)
    return _client


def embed(texts: List[str], task_type: str) -> List[List[float]]:
    """task_type: 文書側は 'RETRIEVAL_DOCUMENT'、質問側は 'RETRIEVAL_QUERY'。"""
    from google.genai import types
    out: List[List[float]] = []
    for i in range(0, len(texts), 100):  # 1 リクエストあたりの件数上限に合わせて分割
        resp = _get_client().models.embed_content(
            model=config.EMBED_MODEL,
            contents=texts[i:i + 100],
            config=types.EmbedContentConfig(
                task_type=task_type, output_dimensionality=config.EMBED_DIM),
        )
        out.extend(list(e.values) for e in resp.embeddings)
    return out


_EXTRACT_SCHEMA = {
    "type": "object",
    "properties": {
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "type": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["name", "type", "description"],
            },
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "relation": {"type": "string"},
                    "target": {"type": "string"},
                },
                "required": ["source", "relation", "target"],
            },
        },
    },
    "required": ["entities", "relations"],
}

_EXTRACT_PROMPT = """以下のテキストから知識グラフを抽出してください。

- entities: 重要な固有名・概念。name は表記ゆれのない正式な短い名前、type は「人物」「組織」「場所」
  「概念」「技術」「出来事」などの短い分類、description はテキストに基づく 1〜2 文の説明。
- relations: entities 同士の関係。source / target は entities の name と完全一致させ、
  relation は「所属する」「開発した」のような短い述語にする。
- テキストに書かれていないことは補わない。言語はテキストに合わせる。

# テキスト
{text}
"""


def extract(text: str) -> Dict:
    """チャンク 1 つから {"entities": [...], "relations": [...]} を抽出する。"""
    from google.genai import types
    resp = _get_client().models.generate_content(
        model=config.CHAT_MODEL,
        contents=_EXTRACT_PROMPT.format(text=text),
        config=types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=_EXTRACT_SCHEMA,
        ),
    )
    data = json.loads(resp.text or "{}")
    return {"entities": data.get("entities") or [], "relations": data.get("relations") or []}


_ANSWER_PROMPT = """あなたは知識グラフに基づいて回答するアシスタントです。
下の「コンテキスト」だけを根拠に質問へ答えてください。コンテキストから分からないことは、
推測せず「手元の知識グラフからは分かりません」と述べてください。

# コンテキスト
{context}

# 質問
{question}
"""


def answer(question: str, context: str) -> str:
    resp = _get_client().models.generate_content(
        model=config.CHAT_MODEL,
        contents=_ANSWER_PROMPT.format(context=context, question=question),
    )
    return (resp.text or "").strip()
