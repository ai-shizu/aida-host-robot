# AIDA Bot成果物アーカイブ（2026-12-22）

AIDAの休止中Botが残した成果物のうち、Git上の既存ブランチや `handoff/AIDA-local-20261222/` に未収録だったものを保存したものです。調査やBotの再開は行わず、既存セッションの添付ファイルを確認して収集しました。

## 構成

- `hard-bot/reports/`: 2輪50mm案、頭部脱落、磁石隙間、D30回転実装、キャリア検証などのレポート
- `hard-bot/mechanical-drawings/`: 12月10〜12日の機械設計図PDF（統合版が最新）
- `hard-bot/mechanism-explainer/`: 機構説明動画、WebP、静止画
- `hard-bot/x45-viewer/`: X45比較・viewer表示の検証画像
- `hard-bot/artifact-archives/`: CAD・磁石・接触検証に使われたスクリプトと結果のアーカイブ
- `hard-bot/scripts/final_route_comparison.py`: サーボ配線経路の比較スクリプト（`AIDA_SERVO_VERIFY` を対象checkoutへ設定して実行）
- `product-engineer/procurement/`: 購入表の中間成果物
- `product-engineer/simulation/`: 初期走行シミュレーション動画、時系列図、sweep結果
- `technical-writer/aida-presentation-demo-plan.html`: 発表デモ構成案

## 収集範囲と除外

確認した範囲は、Hard Bot、Technical Writer、Product Engineerの各会話と、そこから起動された子セッションで参照可能な添付ファイルです。

次は重複、個人情報、会話ログ、または一時的な環境設定メモなので収録していません。

- Git上のいずれかのブランチ、または `handoff/AIDA-local-20261222/` と同一内容のファイル
- 学籍番号・氏名を含む提出用資料、ユーザー提供写真、`自主プロ.zip`
- `rec-*` の画面収録・テスト録画（画面や会話ログが写り込む可能性があるため）
- blueprint更新だけを説明する環境設定メモ
- 同名ファイルの古い重複コピー

`AIDA-local-20261222.zip` 本体は、展開済みの12点が同じブランチ内にあるため再収録していません。

## 確認

テキスト、HTML、JSON、Python、ZIP内テキストについて、秘密情報・メールアドレス・ローカル固有パスを検査しました。見つかったローカルパスは環境変数または相対パスへ修正済みです。画像は生成図面・viewer・シミュレーション画面であることを目視確認しました。
