# aida-host-robot

自主プロジェクト演習2026「AIDA」の詳細スケッチ提出用PDFとシステム構成図を生成し、調達・実測準備の資料も管理するリポジトリです。AIDAは、初対面の二人のテーブルを転がるBB-8式ホストロボット(クロス型4輪駆動+磁気結合ヘッド)の企画です。

現在のmainには、ドキュメント生成スクリプトとその入力・出力・参考資料、2026年12月の部品表・発注リストが入っています。ロボットの制御コード、実測ログ、自動テストはまだ含まれていません。

## リポジトリ構成

| パス | 内容 |
| --- | --- |
| `build_pdf.py` | 提出用PDFを組み立てるスクリプト。`jishupro-Scketch2026-ALL.pdf`の3〜4ページ(詳細スケッチ様式)を出力の1〜2ページにコピーして記入し、`png/system_diagram.png`を2ページ目に貼り込み、3ページ目に詳細な部品表を追加する |
| `make_diagram2.py` | 使用シーン、内部構造・ハードウェア、サーバー(判断層)、デモ内容を1枚に描いたシステム構成図を生成するスクリプト |
| `docs/bom-order-2026-12.md` | 2026年12月の部品表・発注リスト。12/14の転がり実測と12/21の頭部保持実測に向けた購入方針、候補部品、納期リスク、到着後確認、電源構成、球側/頭部インターフェースのたたき台を記載 |
| `jishupro-Scketch2026-ALL.pdf` | 公式様式PDF。1〜2ページはラフスケッチ様式、3〜4ページは詳細スケッチ様式。生成スクリプトが読むのは3〜4ページ |
| `png/system_diagram.png` | `make_diagram2.py`が生成する構成図。`build_pdf.py`の入力でもある |
| `03260259-石津敦貴.pdf` | `build_pdf.py`が生成する提出用PDF(3ページ) |
| `fonts/NotoSansCJKjp-Regular.otf`, `fonts/NotoSansCJKjp-Bold.otf` | `make_diagram2.py`が使うフォント |

次のPDFは参考資料として保存されていますが、2つの生成スクリプトからは直接参照されません。

- `2026-12-04_詳細スケッチ_提出案.pdf`
- `2026自主プロガイダンス資料20260930verFIX.pdf`
- `ラフスケッチ最終版.pdf`
- `演習日程表2026-1006.pdf`

## 必要環境

- Python 3
- Pythonパッケージ: PyMuPDF, matplotlib
- `build_pdf.py`用のIPA Gothicフォント: `/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`

Debian/Ubuntuでは次で依存関係を入れられます。

```sh
python3 -m pip install PyMuPDF matplotlib
sudo apt-get update
sudo apt-get install -y fonts-ipafont-gothic
```

`build_pdf.py`はIPA Gothicのパスを`/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`に固定して参照します。`make_diagram2.py`はリポジトリ内のNoto Sans CJK JPフォントを使います。

## 生成方法

リポジトリのルートで実行します。

```sh
python3 make_diagram2.py
python3 build_pdf.py
```

`build_pdf.py`は`make_diagram2.py`を自動実行しません。構成図を変更したときは、先に`make_diagram2.py`を実行して`png/system_diagram.png`を更新してから`build_pdf.py`を実行してください。どちらのスクリプトも既存の出力ファイルを上書きします。

## 出力と確認

`make_diagram2.py`は`png/system_diagram.png`を保存します。スクリプト内で収まり具合を検査しているテキストがすべて枠内に収まったときは`all fit`を表示します。収まらなかった場合は`OVERFLOW [...]`と`has overflow`を表示しますが、それでもPNGは保存されます。

`build_pdf.py`は`03260259-石津敦貴.pdf`を保存します。実行中は各文章ブロックや表の終端位置を表示します。`OVERFLOW`を含む行が出た場合は様式や表からはみ出しているのでPDFを確認してください。警告が出てもスクリプトは最後まで実行され、PDFは保存されます。

このリポジトリには自動テストやCIはありません。生成後は次を手動で確認してください。

1. `make_diagram2.py`が`all fit`を表示したこと
2. `build_pdf.py`の出力に`OVERFLOW`がないこと
3. `png/system_diagram.png`と`03260259-石津敦貴.pdf`を開き、表示崩れがないこと

## 編集時の注意

提出文、スケジュール、部品表は`build_pdf.py`内の文字列と配列に直接書かれています。構成図の図形、ラベル、注記は`make_diagram2.py`に書かれています。PDFやPNGを手で編集するのではなく、スクリプトを編集して再生成します。

`png/system_diagram.png`と`03260259-石津敦貴.pdf`は生成物ですがgit管理下にあります。PDFは内容が同じでも再生成のたびにバイト列が変わり、git上で差分として出ることがあります。

## 調達・実測準備

- [2026-12 部品表・発注リスト](docs/bom-order-2026-12.md): 12/14転がり実測、12/21頭部保持実測に向けた購入方針・候補部品・納期リスク。電源構成と球側/頭部インターフェースのたたき台も含む
