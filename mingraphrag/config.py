"""設定。すべて環境変数（またはリポ直下の .env）で上書きできる。"""

import os
import re
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

# --- Neo4j ---
# 既定値は同梱の docker-compose.yml（専用 Neo4j・127.0.0.1 のみ公開）に合わせてある。
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7692")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "mingraphrag")

# ラベルと index 名は差し替え可能（テストは別ラベルを使い、本体のデータに触れない）。
LABEL = os.getenv("MINGRAPHRAG_LABEL", "MinEntity")
if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", LABEL):
    raise ValueError(f"MINGRAPHRAG_LABEL が不正です: {LABEL!r}")
VECTOR_INDEX = f"{LABEL.lower()}_embedding_index"

# --- Gemini ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
EMBED_MODEL = os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001")
EMBED_DIM = int(os.getenv("GEMINI_EMBED_DIM", "768"))
CHAT_MODEL = os.getenv("GEMINI_CHAT_MODEL", "gemini-3.6-flash")

# --- 取り込み ---
CHUNK_CHARS = int(os.getenv("MINGRAPHRAG_CHUNK_CHARS", "1500"))
MAX_DESCRIPTION_CHARS = 800

# --- 検索 ---
TOP_K = int(os.getenv("MINGRAPHRAG_TOP_K", "5"))            # ベクトル検索の seed 数
PATHS_PER_SEED = int(os.getenv("MINGRAPHRAG_PATHS_PER_SEED", "25"))  # seed ごとの 1〜2 ホップ経路の上限
MAX_EDGES = int(os.getenv("MINGRAPHRAG_MAX_EDGES", "60"))   # コンテキストに入れるエッジ総数の上限
