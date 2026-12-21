"""CLI: python -m mingraphrag {ingest,import,ask,stats,clear}"""

import argparse

from . import config
from .ingest import import_file, ingest_file
from .query import ask
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(prog="mingraphrag", description="最小構成の GraphRAG")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ingest", help="テキストファイル（.txt/.md・UTF-8）を取り込む")
    p.add_argument("paths", nargs="+")
    p = sub.add_parser("import", help="抽出済みのグラフ（JSON）を読み込む")
    p.add_argument("paths", nargs="+")
    p = sub.add_parser("ask", help="質問に答える")
    p.add_argument("question")
    p.add_argument("--show-context", action="store_true", help="LLM に渡したコンテキストも表示する")
    sub.add_parser("stats", help="ノード数・エッジ数を表示する")
    p = sub.add_parser("clear", help=f":{config.LABEL} ノードを全削除する")
    p.add_argument("--yes", action="store_true", help="確認なしで削除する")
    args = parser.parse_args()

    store = Store()
    try:
        if args.cmd in ("ingest", "import"):
            store.setup()
            load = ingest_file if args.cmd == "ingest" else import_file
            for path in args.paths:
                print(f"{path}: {load(path, store)}")
        elif args.cmd == "ask":
            answer, context = ask(args.question, store)
            if args.show_context:
                print(context, end="\n\n---\n\n")
            print(answer)
        elif args.cmd == "stats":
            print(store.stats())
        elif args.cmd == "clear":
            if args.yes or input(f":{config.LABEL} を全削除しますか？ [y/N] ").lower() == "y":
                print(f"deleted: {store.clear()}")
    finally:
        store.close()


if __name__ == "__main__":
    main()
