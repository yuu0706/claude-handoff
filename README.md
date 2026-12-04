# claude-handoff

| 項目 | 内容 |
| --- | --- |
| 対象 | Claude Codeの会話を切り替えても作業を続けるための、引き継ぎ資料の決まりと道具 |
| 動作環境 | Claude Code、Python 3（標準ライブラリのみを使用する） |
| ライセンス | MIT（[LICENSE](LICENSE)） |

本リポジトリは、作業ごとの引き継ぎ資料をClaudeに書かせ、次の会話で読ませるための決まりと道具を配布する。Claudeは作業の節目で資料を更新する。新しい会話の開始時には、資料の一覧がClaudeに知らされる。利用者が続ける作業を名指しすると、Claudeはその資料を読んで続きに入る。

## 1. 構成

| ファイル | 役割 |
| --- | --- |
| [rules/handoff.md](rules/handoff.md) | Claudeが従う決まりである。資料の置き場所、名前の付け方、書き出す節目、書く中身、読み込む条件、終わった資料の扱いを定める |
| [bin/handoff.py](bin/handoff.py) | 資料の一覧・作成・保管と、会話の開始時の知らせを行う道具である |

引き継ぎ資料そのものは、本リポジトリに含めない。資料は利用者の端末の置き場所に作成される。

## 2. 道具のコマンド

| コマンド | 動作 |
| --- | --- |
| `handoff.py list [語 ...]` | 保管済みを除く資料の一覧を表示する。語を指定すると、名前・題名・課題キー・リポジトリ・ブランチ・案件の呼び名にすべての語を含む資料に絞る |
| `handoff.py new --project <案件> --task <作業> --title <題名>` | ひな形から資料を作成する。ファイル名には開始日が付く |
| `handoff.py archive <案件>/<作業>` | 終わった作業の資料を`archive`フォルダーへ移動する。削除はしない |
| `handoff.py hook` | 会話の開始時の知らせをJSONで出力する。資料が無ければ何も出力しない |

`new`は、案件のフォルダーが無いときに作成を中止し、既存の案件の名前を表示する。新しい案件として作成するときは`--new-project`を付ける。同じ作業の名前の資料がすでにあるときも、作成を中止する。

各コマンドの引数は`handoff.py <コマンド> --help`で表示される。

## 3. 資料の置き場所

置き場所の既定は`~/.local/state/handoff`である。環境変数`HANDOFF_ROOT`で変更することができる。

```text
~/.local/state/handoff/
├── projects.md                        案件の台帳
├── <案件>/
│   ├── <開始日>-<作業>.md             引き継ぎ資料
│   ├── <まとまり>/<開始日>-<作業>.md  大きい案件で使用する段
│   └── archive/                       保管先
```

案件・まとまり・作業の名前には、半角の英小文字・数字・ハイフンを使用する。

台帳`projects.md`は、案件名・呼び名・その案件に属するリポジトリ名の型を1行ずつ持つ表である。型はカンマで区切り、`*`を使用することができる。`list`と`hook`は、今いるリポジトリを触る資料、同じ案件の資料、その他の順に資料を並べる。

```markdown
| 案件 | 呼び名 | リポジトリ |
| --- | --- | --- |
| sample-app | サンプルアプリ | sample-app-*, sample-infra |
```

## 4. 入れ方

### 4.1 cloneして配置する

決まり`rules/handoff.md`は、道具の場所を`~/.config/ai-agents/bin/handoff.py`と書いている。次の手順は、道具をその場所へリンクし、決まりをClaude Codeの利用者単位のrulesのフォルダーへ複製する。

```sh
git clone https://github.com/yuu0706/claude-handoff ~/claude-tools/claude-handoff
mkdir -p ~/.claude/rules ~/.config/ai-agents/bin
cp ~/claude-tools/claude-handoff/rules/handoff.md ~/.claude/rules/handoff.md
ln -s ~/claude-tools/claude-handoff/bin/handoff.py ~/.config/ai-agents/bin/handoff.py
```

道具を別の場所に置くときは、複製した`~/.claude/rules/handoff.md`の道具のパスと、次の節のhookのパスを書き換える。

### 4.2 会話の開始時の知らせを設定する

`~/.claude/settings.json`の`hooks.SessionStart`に、次の項目を追加する。すでに`SessionStart`の配列があるときは、配列の要素として追加する。

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python3 -I \"$HOME/.config/ai-agents/bin/handoff.py\" hook 2>/dev/null || true",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

`hook`は、処理に失敗しても終了コード0で終わり、会話の開始を止めない。

## 5. 使い方

資料の作成と更新は、決まりに従ってClaudeが行う。利用者が行う操作は次のとおりである。

| 場面 | 操作 |
| --- | --- |
| 作業を続ける | 新しい会話の開始時に表示される一覧から、続ける作業の名前をClaudeに伝える |
| 資料を今すぐ更新させる | 「引き継ぎを更新して」とClaudeに伝える |
| 資料を自分で探す | `python3 ~/.config/ai-agents/bin/handoff.py list <語>`を実行する |

Claudeは、名指しされた資料のみを読む。名指しが無ければ、資料を読まない。

## 6. 更新と外し方

| 操作 | 手順 |
| --- | --- |
| 更新 | cloneした場所で`git pull`を実行し、`rules/handoff.md`を`~/.claude/rules/`へ複製し直す |
| 外す | `~/.claude/rules/handoff.md`と`~/.config/ai-agents/bin/handoff.py`を削除し、`settings.json`から4.2の項目を削除する |

外しても、置き場所の引き継ぎ資料は残る。

## 7. ライセンス

MIT Licenseである。全文は[LICENSE](LICENSE)にある。
