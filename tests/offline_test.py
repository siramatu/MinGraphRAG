"""Gemini を偽物に差し替えて、取り込み〜検索〜コンテキスト生成を実 Neo4j で通す結合テスト。

API キー不要。専用ラベルを使い、終了時に自分のノードだけ消す。
    python3 tests/offline_test.py
"""

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["MINGRAPHRAG_LABEL"] = "MinEntityTest"
os.environ["GEMINI_EMBED_DIM"] = "64"
os.environ["MINGRAPHRAG_CHUNK_CHARS"] = "25"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from mingraphrag import config, ingest, llm, query  # noqa: E402
from mingraphrag.store import Store  # noqa: E402


def fake_embed(texts, task_type):
    """文字 bigram の bag をハッシュで 64 次元に落とす（似た文字列ほど近くなる）。"""
    out = []
    for t in texts:
        v = [0.0] * config.EMBED_DIM
        for i in range(len(t) - 1):
            v[int(hashlib.md5(t[i:i + 2].encode()).hexdigest(), 16) % config.EMBED_DIM] += 1.0
        out.append(v if any(v) else [1.0] * config.EMBED_DIM)
    return out


EXTRACTIONS = {
    "アリス": {"entities": [{"name": "アリス", "type": "人物", "description": "アクメ社の技術者"},
                          {"name": "アクメ社", "type": "組織", "description": "名古屋の企業"}],
              "relations": [{"source": "アリス", "relation": "所属する", "target": "アクメ社"}]},
    "名古屋": {"entities": [{"name": "アクメ社", "type": "組織", "description": "ロボットを作る"}],
              # 「名古屋市」は entities に無い端点 → 説明なしノードとして補完されること
              "relations": [{"source": "アクメ社", "relation": "所在する", "target": "名古屋市"}]},
    "ボブ": {"entities": [{"name": "ボブ", "type": "人物", "description": "無関係な人"},
                        {"name": "ｚｅｔａ　社", "type": "組織", "description": "別の会社"}],
            "relations": [{"source": "ボブ", "relation": "所属する", "target": "Zeta 社"}]},
}


def fake_extract(text):
    for key, data in EXTRACTIONS.items():
        if key in text[:6]:
            return data
    return {"entities": [], "relations": []}


llm.embed, llm.extract = fake_embed, fake_extract
llm.answer = lambda question, context: f"ANSWER({len(context)})"

TEXT = "アリスはアクメ社で働く技術者である。\n\n名古屋市にアクメ社はある。ロボットを作る。\n\nボブはZeta社にいる。"


def main():
    assert ingest.chunk_text("a" * 90, 40) == ["a" * 40, "a" * 40, "a" * 10]
    assert ingest.chunk_text("ab\n\ncd\n\n" + "e" * 38, 40) == ["ab\n\ncd", "e" * 38]
    assert ingest.entity_id(" ｚｅｔａ　社 ") == ingest.entity_id("Zeta 社") == "zeta 社"

    store = Store()
    try:
        store.clear()
        store.setup()
        store.setup()  # 冪等
        result = ingest.ingest_text(TEXT, store)
        assert result == {"chunks": 3, "entities": 5, "relations": 3}, result
        assert store.stats() == {"entities": 5, "relations": 3}

        # チャンクをまたいだ説明の統合
        assert store.descriptions(["アクメ社"])["アクメ社"] == "名古屋の企業 / ロボットを作る"

        # 再取り込みで増えない（MERGE・説明の重複追記なし）
        ingest.ingest_text(TEXT, store)
        assert store.stats() == {"entities": 5, "relations": 3}
        assert store.descriptions(["アクメ社"])["アクメ社"] == "名古屋の企業 / ロボットを作る"

        # 抽出済み JSON の import: 既存ノードとは名寄せされ、新しいノードとエッジだけ増える
        graph = {"entities": [{"name": "名古屋市", "type": "場所", "description": "愛知県の都市"}],
                 "relations": [{"source": "名古屋市", "relation": "属する", "target": "愛知県"}]}
        path = Path(tempfile.mkdtemp()) / "graph.json"
        path.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
        assert ingest.import_file(str(path), store) == {"entities": 2, "relations": 1}
        assert store.stats() == {"entities": 6, "relations": 4}
        assert store.descriptions(["名古屋市"])["名古屋市"] == "愛知県の都市"
        store._run(f"MATCH (n:{config.LABEL} {{id: '愛知県'}}) DETACH DELETE n")

        # seed=アリス → 1ホップ:アクメ社 → 2ホップ:名古屋市。ボブ側の成分には届かない。
        seeds = store.search(fake_embed(["アリス: アクメ社の技術者"], "")[0], 1)
        assert [s["id"] for s in seeds] == ["アリス"], seeds
        edges = store.expand(["アリス"], 15, 60)
        triples = {(e["source"]["name"], e["relation"], e["target"]["name"]) for e in edges}
        assert triples == {("アリス", "所属する", "アクメ社"), ("アクメ社", "所在する", "名古屋市")}, triples

        # 上限: 1 ホップ目が優先して残る
        assert [e["relation"] for e in store.expand(["アリス"], 15, 1)] == ["所属する"]
        assert len(store.expand(["アリス"], 1, 60)) == 1

        context = query.build_context(seeds, edges)
        assert "- アリス（人物）: アクメ社の技術者" in context
        assert "- アクメ社 -[所在する]-> 名古屋市" in context
        assert "ボブ" not in context
        print(context)

        answer, ctx = query.ask("アリスはどこで働いている？", store)
        assert answer.startswith("ANSWER(") and ctx

        store.clear()
        assert query.ask("何か", store)[1] == ""
        print("\nOK")
    finally:
        store.clear()
        store.close()


if __name__ == "__main__":
    main()
