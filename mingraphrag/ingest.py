"""取り込み: テキスト → チャンク → LLM 抽出 → 埋め込み → Neo4j。

抽出済みのグラフ（JSON）を読み込む import も、抽出より後ろは同じ処理を通る。
"""

import json
import re
import unicodedata
from pathlib import Path
from typing import Dict, Iterable, List

from . import config, llm
from .store import Store


def chunk_text(text: str, size: int = config.CHUNK_CHARS) -> List[str]:
    """空行区切りの段落を size 文字まで詰める。size を超える段落は機械的に切る。"""
    pieces: List[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        pieces.extend(para[i:i + size] for i in range(0, len(para), size))
    chunks, buf = [], ""
    for p in pieces:
        if buf and len(buf) + len(p) + 2 > size:
            chunks.append(buf)
            buf = p
        else:
            buf = f"{buf}\n\n{p}" if buf else p
    if buf:
        chunks.append(buf)
    return chunks


def entity_id(name: str) -> str:
    """表記ゆれを吸収した id（NFKC・小文字・空白圧縮）。同じ id は同一エンティティとして統合される。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", name)).strip().lower()


def _merge_description(existing: str, new_parts: List[str]) -> str:
    merged = existing
    for part in new_parts:
        part = part.strip()
        if part and part not in merged:
            merged = f"{merged} / {part}" if merged else part
    return merged[:config.MAX_DESCRIPTION_CHARS]


def save_graphs(graphs: Iterable[Dict], store: Store) -> Dict[str, int]:
    """{"entities": [...], "relations": [...]} の列を、名寄せ・埋め込みして保存する。"""
    entities: Dict[str, Dict] = {}   # id -> {name, type, parts}
    relations = set()                # (source_id, relation, target_id)

    def touch(name: str, type_: str = "その他", description: str = "") -> str:
        eid = entity_id(name)
        if eid:
            ent = entities.setdefault(eid, {"name": name.strip(), "type": type_, "parts": []})
            if description:
                ent["parts"].append(description)
        return eid

    for data in graphs:
        for e in data.get("entities") or []:
            touch(e.get("name", ""), e.get("type") or "その他", e.get("description", ""))
        for r in data.get("relations") or []:
            # 抽出器が entities に無い名前を端点にした場合も、説明なしのノードとして受ける。
            src, tgt = touch(r.get("source", "")), touch(r.get("target", ""))
            rel = (r.get("relation") or "").strip()
            if src and tgt and rel and src != tgt:
                relations.add((src, rel, tgt))

    if not entities:
        return {"entities": 0, "relations": 0}

    ids = list(entities)
    existing = store.descriptions(ids)   # 既存ノードの説明に追記する形で統合
    rows = []
    for eid in ids:
        ent = entities[eid]
        rows.append({"id": eid, "name": ent["name"], "type": ent["type"],
                     "description": _merge_description(existing.get(eid, ""), ent["parts"])})
    vectors = llm.embed([f"{r['name']}: {r['description']}" for r in rows], "RETRIEVAL_DOCUMENT")
    for row, vec in zip(rows, vectors):
        row["embedding"] = vec

    store.upsert_entities(rows)
    store.upsert_relations([{"source": s, "type": rel, "target": t} for s, rel, t in relations])
    return {"entities": len(rows), "relations": len(relations)}


def ingest_text(text: str, store: Store) -> Dict[str, int]:
    chunks = chunk_text(text)
    result = save_graphs((llm.extract(chunk) for chunk in chunks), store)
    return {"chunks": len(chunks), **result}


def ingest_file(path: str, store: Store) -> Dict[str, int]:
    return ingest_text(Path(path).read_text(encoding="utf-8"), store)


def import_file(path: str, store: Store) -> Dict[str, int]:
    """抽出済みのグラフ（llm.extract() の戻り値と同じ形の JSON）を読み込む。LLM による抽出は行わない。"""
    return save_graphs([json.loads(Path(path).read_text(encoding="utf-8"))], store)
