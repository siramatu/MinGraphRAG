# MinGraphRAG

**GraphRAG の仕組みを、読み切れる量のコードで学ぶための最小実装**です。
Python 約 450 行・6 ファイルで、次のことをします。

1. 「もの」と「その間の関係」からなるグラフを Neo4j に保存する。グラフは、文章から AI（Gemini）に取り出させるか、できあがったものを読み込む
2. 質問が来たら、質問に近い「もの」を探し、そこから関係を 2 つ先までたどって材料を集める
3. 集めた材料だけを根拠に、AI に答えさせる

```
【取り込み】 文章 ──► チャンクに分割 ──► エンティティと関係を抽出 ──┐
             (ingest)                    (Gemini)                  ├─► 埋め込み ──► Neo4j に保存
             抽出済みのグラフ（JSON） ─────────────────────────────┘   (Gemini)
             (import)

【質問】     質問 ──► 埋め込み ──► 近いノードを検索 ──► 周辺 2 ホップを展開 ──► 回答を生成
                     (Gemini)     (ベクトル index)     (グラフ探索)           (Gemini)
```

仕組みの解説は **[docs/how_it_works.md](docs/how_it_works.md)** にあります。
まず下の手順で動かし、そのあと解説を読みながらコードを追うのがおすすめです。

---

## 1. 準備するもの

| 必要なもの | 確認方法 | 備考 |
|---|---|---|
| Python 3.10 以降 | `python3 --version` | |
| Docker | `docker --version` | Neo4j（グラフデータベース）を動かすのに使います |
| Gemini の API キー | [Google AI Studio](https://aistudio.google.com/apikey) で発行 | 取り込みと質問のたびに API を呼びます（利用量に応じて課金されることがあります） |

## 2. セットアップ

```bash
# ① Python ライブラリを入れる
pip install -r requirements.txt

# ② 設定ファイルを作り、GEMINI_API_KEY= の右側に API キーを書く
cp .env.example .env

# ③ Neo4j を起動する（初回はイメージのダウンロードで少し時間がかかります）
docker compose up -d
```

Neo4j はこのプロジェクト専用のものが、自分の PC の中だけで動きます。

| 用途 | アドレス | ユーザー / パスワード |
|---|---|---|
| プログラムからの接続（bolt） | `bolt://localhost:7692` | `neo4j` / `mingraphrag` |
| ブラウザで見る画面 | http://localhost:7478 | 同上 |

API キーなしで、まず Neo4j 側だけ正しく動くか確かめられます（AI の部分を偽物に差し替えたテストです）。

```bash
python3 tests/offline_test.py     # 最後に OK と出れば成功
```

## 3. 動かしてみる

### サンプルの知識グラフを読み込む

[data/sf_example.json](data/sf_example.json) は、2080 年ごろの名古屋を舞台にした**架空世界の知識グラフ**です。
人物・組織・AI・作品・製品・出来事など 311 個のノードと、1,435 本の関係が入っています。
すでにグラフの形になっているので、AI による抽出は行わず、埋め込みだけ作って保存します（20 秒ほど）。

```bash
python3 -m mingraphrag import data/sf_example.json
```

```
data/sf_example.json: {'entities': 311, 'relations': 1435}
```

### 質問する

`--show-context` を付けると、AI に渡した材料（コンテキスト）も表示されます。
**GraphRAG を理解するうえで一番大事なのはこの材料のほう**なので、最初は必ず付けてください。

```bash
python3 -m mingraphrag ask "映画『鯱の記憶』の原作小説を書いたのは誰？" --show-context
```

```
## エンティティ
- 鯱の記憶（Work）: genre: SF, label_en: Memory of the Shachi, publication_date: 2076-10-01, work_type: film
- 記憶を継ぐ（Value）: label_en: Carrying memory
  …
- 軌道エレベータの下で（Work）: genre: SF, label_en: Beneath the Orbital Elevator, publication_date: 2072-05-10, work_type: novel
  …
- 八事 かなめ（Person）: SF作家。名古屋の軌道エレベータを舞台にした小説で知られる。（date_of_birth: 2049-08-30, …）
  …
## 関係
  …
- 軌道エレベータの下で -[AUTHOR（object_of_statement_has_role: author）]-> 八事 かなめ
  …
- 鯱の記憶 -[BASED_ON]-> 軌道エレベータの下で
  …
---

映画『鯱の記憶』の原作小説『軌道エレベータの下で』を書いたのは、**八事 かなめ**です。
```

（実際のコンテキストは 60 本ほどの関係を含む長いもので、上は該当箇所だけを抜き出しています。
回答の言い回しは実行ごとに少し変わります。）

「鯱の記憶」のノードには、原作者のことは何も書かれていません。それでも答えられるのは、
`鯱の記憶 → 軌道エレベータの下で → 八事 かなめ` と**関係を 2 つつないで**材料を集めているからです。

ほかにも、次のような質問を試せます。

| 質問 | 結果 |
|---|---|
| `月の土を使う陶芸家の師匠は誰？` | 名前を言わなくても「瀬戸 ことり」を見つけ、師匠の「関 鉄心」を答える |
| `家庭用ロボットを作っている会社の親会社はどこ？` | 「金鯱ロボティクス」→「尾張重工株式会社」 |
| `金鯱ロボティクスの代表は誰で、どのような存在？` | 代表は AI（電子法人）の「鯱鉾」 |
| `尾張 美咲の好きな食べ物は？` | グラフに無い情報なので「手元の知識グラフからは分かりません」 |
| `シャチ-X1 を設計した人の父親は誰？` | **既定の設定では答えられません。** 理由と直し方は [5 章](#5-設定を変えて実験する) |

### グラフを目で見る

http://localhost:7478 を開いてログインし、次を実行すると、質問に使われたあたりのグラフが図で表示されます。

```cypher
MATCH p = (:MinEntity {name: "鯱の記憶"})-[:RELATES*1..2]-(:MinEntity) RETURN p LIMIT 50
```

### 自分の文章からグラフを作る

文章（.txt / .md）を渡すと、AI がエンティティと関係を取り出してグラフにします。
短いサンプル [examples/sample.md](examples/sample.md) で試せます。

```bash
python3 -m mingraphrag ingest examples/sample.md
```

```
examples/sample.md: {'chunks': 1, 'entities': 9, 'relations': 9}
```

`entities` と `relations` の数は AI の抽出結果なので、実行ごとに多少変わります。
取り込んだものは、すでにあるグラフに追加されます（同じ名前のノードは 1 つにまとまります）。
サンプルの世界と混ぜたくないときは、先に `clear` で消してください。

### コマンド一覧

| コマンド | すること |
|---|---|
| `python3 -m mingraphrag import ファイル...` | 抽出済みのグラフ（JSON）を読み込む |
| `python3 -m mingraphrag ingest ファイル...` | 文章（.txt / .md・UTF-8）からグラフを抽出して取り込む |
| `python3 -m mingraphrag ask "質問" [--show-context]` | 質問に答える |
| `python3 -m mingraphrag stats` | ノード数・エッジ数を表示する |
| `python3 -m mingraphrag clear` | 取り込んだグラフを全部消す |

Neo4j の停止は `docker compose down`、データごと消すなら `docker compose down -v` です。

## 4. コードの読み方

処理の流れに沿って、この順に読むと追いやすいです。

| 順 | ファイル | 行数 | 役割 |
|---|---|---|---|
| 1 | `mingraphrag/__main__.py` | 48 | コマンドの入口。どの関数が呼ばれるかが分かる |
| 2 | `mingraphrag/ingest.py` | 102 | 取り込み。チャンク分割 → 抽出 → 名寄せ → 埋め込み → 保存 |
| 3 | `mingraphrag/query.py` | 38 | 質問。検索 → 2 ホップ展開 → コンテキスト作成 → 回答 |
| 4 | `mingraphrag/store.py` | 114 | Neo4j とのやりとり（Cypher はすべてここ） |
| 5 | `mingraphrag/llm.py` | 117 | Gemini とのやりとり（プロンプトはすべてここ） |
| 6 | `mingraphrag/config.py` | 36 | 設定値 |

データの形（スキーマ）は 1 種類のノードと 1 種類のエッジだけです。

```
(:MinEntity {id, name, type, description, embedding})-[:RELATES {type}]->(:MinEntity)
```

`import` で読み込む JSON は、AI の抽出結果と同じ形です。自分で作ったグラフもこの形にすれば読み込めます。

```json
{
  "entities":  [{"name": "鯱の記憶", "type": "Work", "description": "genre: SF, …"}],
  "relations": [{"source": "鯱の記憶", "relation": "BASED_ON", "target": "軌道エレベータの下で"}]
}
```

### サンプルデータの出どころ

`data/sf_example.json` は、別の Neo4j のダンプ `data/sf_example.dump` を
[tools/neo4j_to_json.py](tools/neo4j_to_json.py) で上の形に変換したものです（手順はスクリプトの冒頭にあります）。
元のグラフは Wikidata 風のスキーマで、ノードの種類（`Person`、`Work` …）や関係名（`BASED_ON`、`AUTHOR` …）、
プロパティ名（`label_en`、`date_of_birth` …）は**元の英語のまま**使っています。
関係に付いていた補足情報（役職や日付など）は、`EMPLOYER（position_held: 社長, start_time: 2031-04-01）` のように関係名の後ろに入れています。

## 5. 設定を変えて実験する

`.env` に書くと既定値を上書きできます（一覧は `.env.example`）。
コマンドの前に `変数=値` を付ければ、その 1 回だけ変えられます。

| 変数 | 既定値 | 意味 |
|---|---|---|
| `GEMINI_CHAT_MODEL` | `gemini-3.6-flash` | 抽出と回答に使うモデル |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001` | 埋め込みに使うモデル |
| `MINGRAPHRAG_TOP_K` | `5` | 質問に近いノード（出発点）を何件拾うか |
| `MINGRAPHRAG_PATHS_PER_SEED` | `25` | 出発点 1 件あたり、たどる経路の上限 |
| `MINGRAPHRAG_MAX_EDGES` | `60` | AI に渡す関係の総数の上限 |
| `MINGRAPHRAG_CHUNK_CHARS` | `1500` | 文章を何文字ごとに区切って抽出にかけるか |

サンプルのグラフは 1 つのノードから出る関係が多く（人物は平均 18 本）、上限の効き方がはっきり見えます。
次の 2 つを実際に試してみてください。

**実験 1: 経路の上限。** 答えは `シャチ-X1 → 尾張 美咲 → 尾張 重蔵` と 2 つ先にあります。

```bash
python3 -m mingraphrag ask "シャチ-X1 を設計した人の父親は誰？"
# → 設計したのは尾張美咲ですが、その父親は…分かりません（2 つ目の関係が上限で切られた）

MINGRAPHRAG_PATHS_PER_SEED=40 python3 -m mingraphrag ask "シャチ-X1 を設計した人の父親は誰？"
# → 尾張 美咲であり、父親は尾張 重蔵です

MINGRAPHRAG_PATHS_PER_SEED=100 python3 -m mingraphrag ask "シャチ-X1 を設計した人の父親は誰？"
# → また分からなくなる（今度は総数の上限 60 で切られた）

MINGRAPHRAG_PATHS_PER_SEED=100 MINGRAPHRAG_MAX_EDGES=200 python3 -m mingraphrag ask "シャチ-X1 を設計した人の父親は誰？"
# → 尾張 重蔵です
```

**実験 2: 出発点の数。**

```bash
MINGRAPHRAG_TOP_K=1 python3 -m mingraphrag ask "映画『鯱の記憶』の原作小説を書いたのは誰？" --show-context
# → 分かりません（出発点が「鯱の記憶」だけになり、原作の作者まで届かない）
```

なぜそうなるかは [解説の 6 章](docs/how_it_works.md#6-うまく答えられないときの調べ方) で説明しています。

## 6. うまくいかないとき

| 症状 | 原因と対処 |
|---|---|
| `GEMINI_API_KEY が未設定です` | `.env` が無いか、キーが空です。手順 2-② を確認してください |
| `ServiceUnavailable` / `Connection refused` | Neo4j が起動していません。`docker compose up -d` のあと 20 秒ほど待ってください |
| `AuthError`（認証失敗） | `.env` の `NEO4J_PASSWORD` と Neo4j 側のパスワードが食い違っています。パスワードは初回起動時に決まるので、変えたい場合は `docker compose down -v` でデータごと作り直します |
| モデルが見つからない（404 / `NOT_FOUND`） | モデル名が変わった可能性があります。`.env` の `GEMINI_CHAT_MODEL` / `GEMINI_EMBED_MODEL` を現在使える名前にしてください |
| `知識グラフが空です` | まだ何も取り込んでいません。`import` か `ingest` を先に実行してください |
| 答えが「分かりません」になる、一覧が途中までしか出ない | `--show-context` で材料を確認してください。必要な関係が入っていなければ、検索の上限で落ちています（[5 章](#5-設定を変えて実験する)、[解説の 6 章](docs/how_it_works.md#6-うまく答えられないときの調べ方)） |

## 7. あえて省いていること

最小構成にするため、次のことはしていません。どれも発展課題として取り組めます
（[解説の 7 章](docs/how_it_works.md#7-発展課題)）。

- 元の文章（チャンク本文）は保存しません。回答に原文の引用は付けられません。
- 同じ名前の別のもの（同名異義）は区別しません。逆に、名前が違う同じもの（「尾張重工株式会社」と「尾張重工」）は別ノードになります。
- 類似度が低い検索結果を捨てる処理（しきい値）はありません。常に上位 k 件を使います。
- たどる関係に優先順位を付けません。上限を超えた分は、質問との関係の深さに関わらず切り捨てます。
- ノードや関係のプロパティは持ちません。日付や役職などは、説明文や関係名の中の文字として入っています。
- PDF や Word は読めません。

## ライセンス

[MIT License](LICENSE)
