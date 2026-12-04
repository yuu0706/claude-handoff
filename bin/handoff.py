#!/usr/bin/env python3
"""引き継ぎ資料（会話をまたいで作業を続けるための資料）の一覧・作成・保管を行う。

置き場所: ~/.local/state/handoff/<案件>/[<まとまり>/]<開始日>-<作業>.md（環境変数 HANDOFF_ROOT で差し替えられる）
案件の台帳: <置き場所>/projects.md（案件名・呼び名・属するリポジトリ名の型の対応）
必要なもの: Python 3 の標準ライブラリだけ（3.9.6 と 3.15.0 で確認）
"""
import argparse
import datetime
import fnmatch
import json
import os
import re
import shutil
import sys

ROOT = os.path.expanduser(os.environ.get("HANDOFF_ROOT") or "~/.local/state/handoff")
REGISTRY = os.path.join(ROOT, "projects.md")
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]*$")
DATED = re.compile(r"^\d{4}-\d{2}-\d{2}-(.+)$")
STATUSES = ("作業中", "待ち", "完了")
HOOK_LIMIT = 5

REGISTRY_TEMPLATE = """# 案件の台帳

案件名・呼び名と、その案件に属するリポジトリ名の型の対応である。型はカンマで区切り、`*` を使える。

| 案件 | 呼び名 | リポジトリ |
| --- | --- | --- |
"""

TEMPLATE = """---
project: {project}
group: {group}
task: {task}
title: {title}
keys: [{keys}]
repos: [{repos}]
branches: [{branches}]
status: 作業中
---

# {title}

## 目標と正本

- 目標:
- 正本:

## 決定事項と理由

## 退けた案

## 残りの作業

- 次の一手:
- 止めている条件:

## 触った場所

## この作業に限る指摘

## 関連の資料
"""


class Stop(Exception):
    """利用者に伝えて止める誤り。"""


def parse_front(path):
    """冒頭の項目を辞書で返す。読めないときは None を返す。"""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines or lines[0].strip() != "---":
        return None
    front = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return front
        key, sep, value = line.partition(":")
        if not sep:
            continue
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            front[key.strip()] = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        else:
            front[key.strip()] = value
    return None


def load_docs():
    """保管済みを除く引き継ぎ資料を返す。"""
    docs = []
    if not os.path.isdir(ROOT):
        return docs
    for base, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(d for d in dirs if d != "archive" and not d.startswith("."))
        parts = os.path.relpath(base, ROOT).split(os.sep)
        if parts == ["."] or len(parts) > 2:
            continue
        for name in sorted(files):
            if not name.endswith(".md"):
                continue
            path = os.path.join(base, name)
            front = parse_front(path)
            docs.append({
                "name": "/".join(parts + [name[:-3]]),
                "path": path,
                "project": parts[0],
                "front": front or {},
                "broken": front is None,
                "mtime": os.path.getmtime(path),
            })
    return docs


def load_registry():
    """台帳を (案件名, 呼び名, 型の一覧) の並びで返す。"""
    rows = []
    try:
        with open(REGISTRY, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return rows
    for line in lines:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 3 or not SLUG.match(cells[0]):
            continue
        rows.append((cells[0], cells[1], [p.strip() for p in cells[2].split(",") if p.strip()]))
    return rows


def repo_of(cwd):
    """cwd を含むリポジトリの名前を返す。リポジトリの外なら None を返す。"""
    cur = os.path.abspath(cwd)
    while True:
        dotgit = os.path.join(cur, ".git")
        if os.path.isdir(dotgit):
            return os.path.basename(cur)
        if os.path.isfile(dotgit):
            # worktree の .git は「gitdir: <元のリポジトリ>/.git/worktrees/<名前>」を指す。
            try:
                with open(dotgit, encoding="utf-8") as f:
                    target = f.read().strip().partition("gitdir:")[2].strip()
            except OSError:
                target = ""
            head, sep, _ = target.partition(os.sep + ".git" + os.sep)
            return os.path.basename(head) if sep else os.path.basename(cur)
        parent = os.path.dirname(cur)
        if parent == cur:
            return None
        cur = parent


def project_of(repo, registry):
    if not repo:
        return None
    for project, _label, patterns in registry:
        if any(fnmatch.fnmatchcase(repo, p) for p in patterns):
            return project
    return None


def ranked(docs, repo, project):
    """今のリポジトリを触る資料、同じ案件の資料、その他の順に、更新の新しい順で並べる。"""
    def relevance(doc):
        if repo and repo in doc["front"].get("repos", []):
            return 2
        if project and doc["project"] == project:
            return 1
        return 0
    for doc in docs:
        doc["relevance"] = relevance(doc)
    return sorted(docs, key=lambda d: (-d["relevance"], -d["mtime"]))


def stamp(mtime, fmt="%Y-%m-%d %H:%M"):
    return datetime.datetime.fromtimestamp(mtime).strftime(fmt)


def haystack(doc, labels):
    """絞り込みで照らす文字列（名前・題名・課題キー・リポジトリ・ブランチ・案件の呼び名）を返す。"""
    front = doc["front"]
    parts = [doc["name"], front.get("title") or "", labels.get(doc["project"]) or ""]
    for key in ("keys", "repos", "branches"):
        value = front.get(key) or []
        parts.extend(value if isinstance(value, list) else [value])
    return " ".join(parts).lower()


def cmd_list(args):
    registry = load_registry()
    repo = repo_of(args.cwd)
    project = project_of(repo, registry)
    labels = {name: label for name, label, _patterns in registry}
    docs = ranked(load_docs(), repo, project)
    words = [w.lower() for w in args.words]
    if words:
        docs = [d for d in docs if all(w in haystack(d, labels) for w in words)]
        print(f"絞り込みの語: {' '.join(args.words)}")
    print(f"引き継ぎ資料: {len(docs)} 件")
    print(f"置き場所: {ROOT}")
    named = "、".join(f"{n}（{l}）" for n, l in sorted(labels.items()) if l)
    if named:
        print(f"案件の呼び名: {named}")
    if repo:
        print(f"現在のリポジトリ: {repo}（案件: {project or '台帳に未登録'}）")
    else:
        print("現在のリポジトリ: なし")
    marks = {2: "このリポジトリ", 1: "同じ案件", 0: ""}
    for i, doc in enumerate(docs, 1):
        front = doc["front"]
        cols = [f"{i}. {doc['name']}", front.get("status") or "状態なし", stamp(doc["mtime"]), front.get("title") or "題名なし"]
        if marks[doc["relevance"]]:
            cols.append(marks[doc["relevance"]])
        if doc["broken"]:
            cols.append("冒頭の項目を読めません")
        print("  ".join(cols))
    return 0


def cmd_hook(args):
    """SessionStart hook 用。資料があるときだけ、知らせを JSON で出す。"""
    cwd = os.getcwd()
    try:
        data = json.load(sys.stdin)
        cwd = data.get("cwd") or cwd
    except (ValueError, OSError, AttributeError):
        pass
    registry = load_registry()
    repo = repo_of(cwd)
    docs = ranked(load_docs(), repo, project_of(repo, registry))
    if not docs:
        return 0
    shown = docs[:HOOK_LIMIT]
    items = "、".join(
        f"{d['name']}（{stamp(d['mtime'], '%m-%d %H:%M')} {d['front'].get('status') or '状態なし'}）" for d in shown
    )
    rest = len(docs) - len(shown)
    message = f"引き継ぎ資料 {len(docs)}件: {items}"
    if rest > 0:
        message += f"、ほか {rest}件"
    message += f"。置き場所は {ROOT}。利用者が続ける作業を名指ししたら、その資料だけを読む。"
    print(json.dumps({
        "systemMessage": message,
        "hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message},
    }, ensure_ascii=False))
    return 0


def existing(path):
    try:
        return sorted(d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)) and d != "archive" and not d.startswith("."))
    except OSError:
        return []


def check_slug(label, value):
    if not SLUG.match(value):
        raise Stop(f"{label} は半角の英小文字・数字・ハイフンで指定してください: {value}")


def same_task(directory, task):
    """directory にある、作業の名前が task の資料のファイル名（開始日の有無を問わない）を返す。"""
    try:
        names = sorted(n for n in os.listdir(directory) if n.endswith(".md"))
    except OSError:
        return []
    found = []
    for name in names:
        stem = name[:-3]
        dated = DATED.match(stem)
        if stem == task or (dated and dated.group(1) == task):
            found.append(name)
    return found


def cmd_new(args):
    check_slug("--project", args.project)
    check_slug("--task", args.task)
    if args.group:
        check_slug("--group", args.group)
    if args.project == "archive" or args.group == "archive":
        raise Stop("archive は保管用の名前のため、案件・まとまりの名前に使えません。")
    project_dir = os.path.join(ROOT, args.project)
    if not os.path.isdir(project_dir) and not args.new_project:
        names = "、".join(existing(ROOT)) or "なし"
        raise Stop(f"案件 {args.project} のフォルダーがありません。既存の案件: {names}\n新しい案件として作る場合は --new-project を付けてください。")
    target_dir = project_dir
    if args.group:
        target_dir = os.path.join(project_dir, args.group)
        if not os.path.isdir(target_dir) and not args.new_group:
            names = "、".join(existing(project_dir)) or "なし"
            raise Stop(f"まとまり {args.group} のフォルダーがありません。案件 {args.project} の既存のまとまり: {names}\n新しいまとまりとして作る場合は --new-group を付けてください。")
    same = same_task(target_dir, args.task)
    if same:
        raise Stop(f"同じ作業の資料がすでにあります: {os.path.join(target_dir, same[0])}")
    path = os.path.join(target_dir, f"{datetime.date.today():%Y-%m-%d}-{args.task}.md")
    repos = list(args.repo)
    if not repos:
        repo = repo_of(args.cwd)
        if repo:
            repos = [repo]
    os.makedirs(target_dir, exist_ok=True)
    if not os.path.exists(REGISTRY):
        with open(REGISTRY, "w", encoding="utf-8") as f:
            f.write(REGISTRY_TEMPLATE)
    body = TEMPLATE.format(
        project=args.project, group=args.group or "", task=args.task, title=args.title.replace("\n", " "),
        keys=", ".join(args.key), repos=", ".join(repos), branches=", ".join(args.branch),
    )
    with open(path, "x", encoding="utf-8") as f:
        f.write(body)
    print("引き継ぎ資料を作成しました。")
    print(f"資料: {path}")
    return 0


def cmd_archive(args):
    name = args.name[:-3] if args.name.endswith(".md") else args.name
    parts = name.strip("/").split("/")
    if len(parts) not in (2, 3) or "archive" in parts or any(p in ("", ".", "..") for p in parts):
        raise Stop(f"名前は <案件>/<作業> か <案件>/<まとまり>/<作業> で指定してください: {args.name}")
    src = os.path.join(ROOT, *parts) + ".md"
    if not os.path.isfile(src):
        same = same_task(os.path.dirname(src), parts[-1])
        if len(same) > 1:
            raise Stop(f"名前が1つに決まりません。開始日を付けて指定してください: {'、'.join(same)}")
        if not same:
            raise Stop(f"資料が見つかりません: {src}")
        parts[-1] = same[0][:-3]
        src = os.path.join(ROOT, *parts) + ".md"
    dest_dir = os.path.join(ROOT, parts[0], "archive", *parts[1:-1])
    dest = os.path.join(dest_dir, parts[-1] + ".md")
    if os.path.exists(dest):
        dest = os.path.join(dest_dir, f"{parts[-1]}-{datetime.datetime.now():%Y%m%d-%H%M%S}.md")
    os.makedirs(dest_dir, exist_ok=True)
    shutil.move(src, dest)
    print("引き継ぎ資料を保管しました。")
    print(f"保管先: {dest}")
    print("元に戻すときは、次のコマンドを実行してください。")
    print(f"mv '{dest}' '{src}'")
    return 0


def main():
    parser = argparse.ArgumentParser(description="引き継ぎ資料の一覧・作成・保管を行います。")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="保管済みを除く資料の一覧を表示します。")
    p.add_argument("words", nargs="*", help="絞り込みの語です。名前・題名・課題キー・リポジトリ・ブランチ・案件の呼び名のすべての語を含む資料だけを表示します。")
    p.add_argument("--cwd", default=os.getcwd(), help="現在のリポジトリを判定するフォルダーです。既定は今いるフォルダーです。")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("hook", help="会話の開始時の知らせを JSON で出力します。資料が無ければ何も出力しません。")
    p.set_defaults(func=cmd_hook)

    p = sub.add_parser("new", help="ひな形から資料を作成します。")
    p.add_argument("--project", required=True, help="案件の名前です。")
    p.add_argument("--group", default="", help="まとまりの名前です。大きい案件だけで使います。")
    p.add_argument("--task", required=True, help="作業の名前です。課題の番号が無い作業は、内容を表す短い名前を付けます。ファイル名には開始日が自動で付きます。")
    p.add_argument("--title", required=True, help="一覧に表示する題名です。")
    p.add_argument("--key", action="append", default=[], help="課題キーです。課題が無ければ省略します。複数回指定できます。")
    p.add_argument("--repo", action="append", default=[], help="触るリポジトリの名前です。省略時は今いるリポジトリです。複数回指定できます。")
    p.add_argument("--branch", action="append", default=[], help="作業のブランチ名です。複数回指定できます。")
    p.add_argument("--new-project", action="store_true", help="案件のフォルダーを新しく作成します。")
    p.add_argument("--new-group", action="store_true", help="まとまりのフォルダーを新しく作成します。")
    p.add_argument("--cwd", default=os.getcwd(), help="現在のリポジトリを判定するフォルダーです。既定は今いるフォルダーです。")
    p.set_defaults(func=cmd_new)

    p = sub.add_parser("archive", help="終わった作業の資料を archive フォルダーへ移動します。削除はしません。")
    p.add_argument("name", help="<案件>/<作業> または <案件>/<まとまり>/<作業> です。開始日は省略できます。")
    p.set_defaults(func=cmd_archive)

    args = parser.parse_args()
    try:
        return args.func(args)
    except Stop as e:
        print(str(e), file=sys.stderr)
        return 1
    except Exception as e:  # hook は会話の開始を止めない。他は理由を1行で伝える。
        if args.command == "hook":
            return 0
        print(f"処理に失敗しました: {type(e).__name__}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
