"""Neo4j ストア。スキーマは (:MinEntity {id,name,type,description,embedding})-[:RELATES {type}]->(:MinEntity) のみ。"""

import logging
from typing import Dict, List

from neo4j import GraphDatabase

from . import config

# 空の DB への初回クエリで出る「プロパティが未定義」警告は無害なので抑える。
logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)

L = config.LABEL
INDEX = config.VECTOR_INDEX


class Store:
    def __init__(self):
        self.driver = GraphDatabase.driver(
            config.NEO4J_URI, auth=(config.NEO4J_USER, config.NEO4J_PASSWORD))

    def close(self) -> None:
        self.driver.close()

    def _run(self, cypher: str, **params) -> List[Dict]:
        with self.driver.session() as s:
            return [r.data() for r in s.run(cypher, **params)]

    # ── スキーマ ──────────────────────────────────────────────
    def setup(self) -> None:
        """一意制約とベクトル index を作る（冪等）。"""
        self._run(f"CREATE CONSTRAINT {L.lower()}_id_unique IF NOT EXISTS "
                  f"FOR (n:{L}) REQUIRE n.id IS UNIQUE")
        self._run(f"""
            CREATE VECTOR INDEX {INDEX} IF NOT EXISTS
            FOR (n:{L}) ON (n.embedding)
            OPTIONS {{indexConfig: {{
                `vector.dimensions`: {int(config.EMBED_DIM)},
                `vector.similarity_function`: 'cosine'
            }}}}
        """)
        self._run("CALL db.awaitIndexes(60)")

    # ── 書き込み ──────────────────────────────────────────────
    def descriptions(self, ids: List[str]) -> Dict[str, str]:
        rows = self._run(f"MATCH (n:{L}) WHERE n.id IN $ids "
                         "RETURN n.id AS id, n.description AS description", ids=ids)
        return {r["id"]: r["description"] or "" for r in rows}

    def upsert_entities(self, rows: List[Dict]) -> None:
        """rows: [{id, name, type, description, embedding}]。name/type は初出を保持する。"""
        self._run(f"""
            UNWIND $rows AS row
            MERGE (n:{L} {{id: row.id}})
            ON CREATE SET n.name = row.name, n.type = row.type
            SET n.description = row.description, n.embedding = row.embedding
        """, rows=rows)

    def upsert_relations(self, rows: List[Dict]) -> None:
        """rows: [{source, target, type}]（source/target はエンティティ id）。"""
        self._run(f"""
            UNWIND $rows AS row
            MATCH (a:{L} {{id: row.source}})
            MATCH (b:{L} {{id: row.target}})
            MERGE (a)-[:RELATES {{type: row.type}}]->(b)
        """, rows=rows)

    # ── 読み取り ──────────────────────────────────────────────
    def search(self, query_embedding: List[float], k: int) -> List[Dict]:
        """ベクトル近傍の上位 k 件（seed）。

        ベクトル index は近似探索で、要求件数が少ないと本当の上位を取りこぼす。
        そこで多めに候補を取り、そこから上位 k 件に絞る。
        """
        return self._run(f"""
            CALL db.index.vector.queryNodes('{INDEX}', $candidates, $qvec) YIELD node, score
            RETURN node.id AS id, node.name AS name, node.type AS type,
                   node.description AS description, score
            ORDER BY score DESC LIMIT $k
        """, k=k, candidates=max(k, 100), qvec=query_embedding)

    def expand(self, seed_ids: List[str], paths_per_seed: int, max_edges: int) -> List[Dict]:
        """seed から 1〜2 ホップのエッジを返す。

        ハブノードで膨らまないよう seed ごとに経路数を切り（短い経路優先）、
        全体でも max_edges で切る（1 ホップ目のエッジ優先）。
        """
        return self._run(f"""
            UNWIND $seed_ids AS sid
            MATCH (seed:{L} {{id: sid}})
            CALL {{
                WITH seed
                MATCH p = (seed)-[:RELATES*1..2]-(:{L})
                RETURN p ORDER BY length(p) LIMIT $paths_per_seed
            }}
            UNWIND relationships(p) AS r
            WITH r, min(length(p)) AS hops
            ORDER BY hops LIMIT $max_edges
            WITH r, startNode(r) AS a, endNode(r) AS b
            RETURN r.type AS relation,
                   {{id: a.id, name: a.name, type: a.type, description: a.description}} AS source,
                   {{id: b.id, name: b.name, type: b.type, description: b.description}} AS target
        """, seed_ids=seed_ids, paths_per_seed=paths_per_seed, max_edges=max_edges)

    # ── 管理 ──────────────────────────────────────────────────
    def stats(self) -> Dict[str, int]:
        nodes = self._run(f"MATCH (n:{L}) RETURN count(n) AS c")[0]["c"]
        edges = self._run(f"MATCH (:{L})-[r:RELATES]->(:{L}) RETURN count(r) AS c")[0]["c"]
        return {"entities": nodes, "relations": edges}

    def clear(self) -> int:
        """このラベルのノードだけを消す（同居する他システムには触れない）。"""
        return self._run(f"MATCH (n:{L}) WITH collect(n) AS ns, count(n) AS c "
                         "FOREACH (n IN ns | DETACH DELETE n) RETURN c")[0]["c"]
