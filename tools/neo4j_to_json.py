"""別の Neo4j にある知識グラフを、MinGraphRAG の import 用 JSON に変換する。

data/sf_example.json は、data/sf_example.dump を次の手順で変換したもの。

    # ① ダンプを使い捨ての Neo4j に読み込んで起動する（neo4j.dump という名前で置く必要がある）
    mkdir /tmp/dumpin && cp data/sf_example.dump /tmp/dumpin/neo4j.dump
    docker volume create sf-tmp
    docker run --rm -v /tmp/dumpin:/dumps:ro -v sf-tmp:/data neo4j:5.26 \
        neo4j-admin database load neo4j --from-path=/dumps --overwrite-destination=true
    docker run -d --rm --name sf-tmp -p 127.0.0.1:7699:7687 -e NEO4J_AUTH=none -v sf-tmp:/data neo4j:5.26

    # ② 変換する
    python3 tools/neo4j_to_json.py bolt://localhost:7699 data/sf_example.json

    # ③ 片付ける
    docker stop sf-tmp && docker volume rm sf-tmp

変換の決まり（元グラフは Wikidata 風のスキーマ。ラベルや関係名は元の英語のまま使う）:
  ノード  name = label_ja / type = ラベル / description = description_ja + その他のプロパティ
  エッジ  relation = 関係タイプ + 修飾プロパティ（例: EMPLOYER（position_held: 社長, start_time: 2031-04-01））
  除外    :SchemaTerm ノード（語彙の定義表であり、世界の中の「もの」ではない）
"""

import json
import sys

from neo4j import GraphDatabase

SKIP_LABELS = {"SchemaTerm"}
# 説明に入れないプロパティ（名前と重複するもの・外部 ID・管理用フラグ）
SKIP_NODE_PROPS = {"qid", "label_ja", "description_ja", "family_name", "given_name", "fictional", "real"}
SKIP_EDGE_PROPS = {"closeMatch", "relatedMatch"}


def fmt(value) -> str:
    if hasattr(value, "latitude"):  # 座標（Point）
        return f"{value.latitude:.4f},{value.longitude:.4f}"
    return str(value)


def props_text(props: dict, skip: set) -> str:
    return ", ".join(f"{k}: {fmt(v)}" for k, v in sorted(props.items()) if k not in skip)


def main(uri: str, out_path: str) -> None:
    driver = GraphDatabase.driver(uri)
    entities, relations = [], []
    with driver.session() as s:
        for rec in s.run("MATCH (n) RETURN labels(n) AS labels, properties(n) AS p ORDER BY n.qid"):
            if SKIP_LABELS & set(rec["labels"]):
                continue
            p = rec["p"]
            extra = props_text(p, SKIP_NODE_PROPS)
            desc = (p.get("description_ja") or "").strip()
            entities.append({
                "name": p["label_ja"],
                "type": rec["labels"][0],
                "description": f"{desc}（{extra}）" if desc and extra else desc or extra,
            })
        for rec in s.run("MATCH (a)-[r]->(b) RETURN a.label_ja AS source, type(r) AS t, "
                         "properties(r) AS p, b.label_ja AS target ORDER BY a.qid, t, b.qid"):
            extra = props_text(rec["p"], SKIP_EDGE_PROPS)
            relations.append({
                "source": rec["source"],
                "relation": f"{rec['t']}（{extra}）" if extra else rec["t"],
                "target": rec["target"],
            })
    driver.close()
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump({"entities": entities, "relations": relations}, f, ensure_ascii=False, indent=1)
    print(f"{out_path}: entities={len(entities)} relations={len(relations)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
