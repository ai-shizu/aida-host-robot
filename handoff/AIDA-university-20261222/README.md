# AIDA university handoff archive

日付: 2026-12-22 JST

このfolderは、大学PCへ移行するための一点読み込み用archiveです。Macのworktreeや未跟踪ファイルに依存せず、購入、印刷、機械検証、ticket、証跡を確認できます。

## 最初に読む順序

1. `PRINT-STATUS.md`。印刷してよいものと保留中のもの
2. `purchase/aida-purchase-university-handoff-2026-12-22.md`。購入手順
3. `BRANCH-MAP.md`。必要なbranchとhead commit
4. `EXCLUSIONS.md`。gitへ入れなかったものと理由
5. `MANIFEST.json`。収録ファイルのsourceとsha256

## 大学PCでの開始

```bash
git clone git@github.com:ai-shizu/aida-host-robot.git
cd aida-host-robot
git switch devin/20261222-university-handoff-archive
```

購入作業へ戻る場合です。

```bash
git switch devin/20261222-production-purchase-decision
```

最新の機械検証へ戻る場合です。

```bash
git switch devin/1798239000-battery-xt30-verification
```

## 現在の要点

- `origin/main` は `2e8158c` です。頭部生産候補は入っていますが、本体2輪差速CADは入っていません。
- purchase branchは `4c45474` です。workbookは51行、商品82,383円、送料見込8,585円、総額見込90,968円です。
- PR74 mechanical branchは `3541c31` です。dual-D30 outputは検証専用です。
- workbook作成時点では発注も支払いも済んでいません。
- 本番印刷セットは未確定です。頭部外装は概念Aで確定していますが、本体印刷は実測と設計統合待ちです。

## Directory layout

| path | content |
| --- | --- |
| `purchase/` | 生産購入workbook、validation、generator、大学向け購入手順 |
| `cad-head-main/` | 頭部生産候補STL、試験ダミーSTL、head validation、head notes |
| `mechanical/body-pr74-current/` | PR74 tracked body STLとvalidation |
| `mechanical/body-dual-d30-validation-only/` | dual-D30検証STL、STEP、3dm、配線図、validation |
| `audit/` | LOCAL-0030監査、PR状態、purchase supplier evidence |
| `tickets/` | AIDA関連local ticket queueのsnapshotとticket UI |
| `local-rendered-explainer/` | このMacで生成したexplainer MP4とPNG |

## 操作ルール

- PR操作はユーザーが行います。
- 発注、支払い、印刷は個別承認です。
- dual-D30案は検証専用です。採用、印刷、マージは別承認です。
- 旧4輪設計STLを本番用として印刷しないでください。
