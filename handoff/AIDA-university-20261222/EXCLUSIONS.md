# Exclusions and normalization notes

このarchiveは「大学PCで作業を再開するために必要な全状態」を対象にしています。ただし次はgitへ入れていません。

## 入れなかったもの

1. `.venv`、`.venv-cad`、`.venv-workbook`。合計約2GBの依存環境で、再生成できます。
2. `node_modules` と `dist`。`npm` で再生成できます。
3. `cad/__pycache__` と `scripts/__pycache__`。
4. supplier pageのraw HTML。第三者analytics、anti-bot token、広告tracking文字列を大量に含みます。代わりにvisible text snapshot、index JSON、scrape log、static factsを保存しています。
5. LOCAL-0024、LOCAL-0025、LOCAL-0026。AIDAではなく個人ファイル整理のticketなので除外しました。
6. Unicode正規化だけが異なる未跟踪PDF。bytesは既存tracking済みPDFと同一です。新しい重複は追加していません。

## 入れたもの

- PR74でignoreされていた `aida_diff_*` のdual-D30検証STL、STEP、3dm
- ローカル生成のexplainer MP4とPNG。既存bot archiveの同名画像とはhashが違うため、別folderへ保存しています
- 購入workbookのtext evidence snapshot
- AIDA関連ticketのsnapshot
- branch map、印刷状態、大学PC再開手順
