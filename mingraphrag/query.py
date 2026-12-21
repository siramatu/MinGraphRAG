"""問い合わせ: 質問を埋め込み → seed 検索 → 周辺 2 ホップ → コンテキスト化 → 応答生成。"""

from typing import Dict, List, Tuple

from . import config, llm
from .store import Store


def retrieve(question: str, store: Store) -> Dict[str, List[Dict]]:
    qvec = llm.embed([question], "RETRIEVAL_QUERY")[0]
    seeds = store.search(qvec, config.TOP_K)
    edges = store.expand([s["id"] for s in seeds], config.PATHS_PER_SEED, config.MAX_EDGES) if seeds else []
    return {"seeds": seeds, "edges": edges}


def build_context(seeds: List[Dict], edges: List[Dict]) -> str:
    """seed を先頭に、周辺ノードの説明と関係トリプルを並べる。"""
    entities = {s["id"]: s for s in seeds}
    for e in edges:
        for node in (e["source"], e["target"]):
            entities.setdefault(node["id"], node)
    lines = ["## エンティティ"]
    for ent in entities.values():
        desc = f": {ent['description']}" if ent.get("description") else ""
        lines.append(f"- {ent['name']}（{ent['type']}）{desc}")
    if edges:
        lines.append("\n## 関係")
        lines.extend(f"- {e['source']['name']} -[{e['relation']}]-> {e['target']['name']}" for e in edges)
    return "\n".join(lines)


def ask(question: str, store: Store) -> Tuple[str, str]:
    """(回答, 使ったコンテキスト) を返す。"""
    found = retrieve(question, store)
    if not found["seeds"]:
        return "知識グラフが空です。先に ingest してください。", ""
    context = build_context(found["seeds"], found["edges"])
    return llm.answer(question, context), context
