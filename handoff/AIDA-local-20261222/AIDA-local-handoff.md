# AIDA ローカル引き継ぎ | 2026年12月22日 午前（日本時間）

## 手元のセッションに最初に渡す依頼

> この引き継ぎ資料と ai-shizu/aida-host-robot の公開済みブランチを読み、2027年1月18日の発表に向け、機構と電装を含む予備なし1台分の購入品を決めてください。先行分だけで終わらず、国内在庫・国内発送元・年末年始の出荷締切・型番・個数・価格・商品リンクをExcel 1冊に統合してください。高品質優先。研究室の3Dプリンタ本体と造形材料は除外。手持ち品の代用は適合が確認できたものだけ。代替候補の二重計上を避け、購入推奨と実装検証の合否を分け、判断できない項目には理由を残してください。PRの更新も手元で行い、注文、決済、予約、店舗連絡、印刷、本番設計の切替、マージはしないでください。

## 再開手順

1. このZIPは資料集であり、Gitリポジトリ本体やセッションの完全なコピーではありません。展開先は既存の作業ツリーの外にします。未コミットの作業やローカル限定の検証用スクリプトは自動では移りません。ログイン情報や秘密鍵はコピーしません。
2. [リポジトリ](https://github.com/ai-shizu/aida-host-robot)にアクセスできるGitHubアカウントを使います。既存の作業に触れないよう、新しい保存先で次を実行できます。購入表のPRの作業ブランチを追跡します。

```sh
git clone --branch devin/1797140000-final-purchase-integration https://github.com/ai-shizu/aida-host-robot.git aida-local
cd aida-local
git remote -v
git status -sb
git log -1 --oneline
```

3. 同梱の購入表は12月20日の比較用です。新しい変更を上書きせず、まずリモートとの差分を確認します。購入表の更新は [PR 58](https://github.com/ai-shizu/aida-host-robot/pull/58) が対象です。電装表の整合検査は `python3 scripts/validate_electrical_design.py`。Excelは再読込して行数、数量、店別小計、総額を照合します。図面は各作業ブランチの検証手順で機械検証し、実測と区別します。
4. 同梱資料をGitに入れる場合は必要なものだけを選び、古い見積と検証専用の図面には日付と用途を明示します。認証情報、個人情報、マシン固有のパスがないかを確認します。同じPRの更新は書き込み権限がある場合のみ同じ作業ブランチに通常のpushを行います。強制push、検証案の一括マージは不要です。

## 購入表の読み方

12月20日版で国内在庫と発送元を確認した34件48,568円、未確認12件24,869円、計46件73,437円。送料別。これは完成機の総額ではありません。電源基板2枚、電源固定ねじ、電池コネクタ、ヒューズ、磁石などは発注数ゼロです。これらは不要という意味ではありません。12月22日の再調査と機構側の購入決定は途中で休止。発注なし。

12月22日午前の途中情報（発注前に再確認）：
- [アクリ屋](https://www.acry-ya.com/products/detail/126/)の球殻は外径150mm、厚さ2.5mm、フランジなしを2個。正式注文後の出荷目安は12月25日から28日。納品確約ではありません。
- [オヤイデ](https://shop.oyaide.com/)は12月26日15時の当日発送締切、以降は1月5日から順次発送との調査メモ。モノタロウは12月28日最終出荷予定で、品目ごとに締切が異なります。
- [秋月のMG12](https://akizukidenshi.com/catalog/g/g130984/)は1個2,300円で2個必要。年内出荷の個別締切は未確認。丸型表示、音声アンプ、6V電源などは国内発送と年内出荷を優先して再確認します。

## 未解決点と参照先

- 機構は車輪間隔50mmの2輪。電源は [PR 68](https://github.com/ai-shizu/aida-host-robot/pull/68) の5V＋6V案が基準。5V電源裏の絶縁は測定誤差を差し引いた上下隙間0.500mm以上、車輪は全周で1.5mm以上が必要。5Vを2枚使う幅59.5mm案は検証専用で、同梱の比較図は製作用ではありません。
- 検証案の電池スペースにXT30Uとヒューズを長手方向に並べる場合の残りは14.9mm、積む場合は固定材込み0.8mm。現行案の限界値ではありません。サーボ電源線を外径2.4mmにまとめた仮経路は現行案でシャーシに0.401mm重なり、比較案のフレーム隙間も0.073mm。端末、曲げ、固定は実測が必要です。
- [ND0037](https://www.magfine.com/products/detail/4671)はCAD上は入るものの、接着層0.3mmと厚さ上限で球殻まで最小0.226mmの試算。保持力の同等性は未確認です。停止試験は静止開始でも条件により頭部が外れます。30mm走行後の正確な静止と頭部保持は未達です。
- 試験用の旧設定は首振りが音声用GPIO15のまま。PR 49で首振りGPIO12、音声GPIO13から15に合わせており、未統合です。実機に旧設定を書き込まないこと。走行系のシミュレーション調整を実機の既定値に反映しないこと。

## 未マージPRの索引

12月22日取得。各行は作業ブランチから取り込み先の順です。作業開始時にGitHubで状態を確認してください。

- [74 docs(cad): 電池側XT30/ヒューズ実装を独立検証](https://github.com/ai-shizu/aida-host-robot/pull/74)　devin/1798239000-battery-xt30-verification から devin/1797762136-asymmetric-power-carrier-validation へ
- [73 feat(cad): dual D30非対称電源キャリア検証を追加](https://github.com/ai-shizu/aida-host-robot/pull/73)　devin/1797762136-asymmetric-power-carrier-validation から devin/1797703333-power-carrier-mount へ
- [72 feat(sim): 法線磁気吸着力の走行影響を分離](https://github.com/ai-shizu/aida-host-robot/pull/72)　devin/1797759034-magnet-normal-force-isolation から devin/1797697929-closed-loop-braking へ
- [71 test(sim): 固定50mm機構の接触ばらつきを評価](https://github.com/ai-shizu/aida-host-robot/pull/71)　devin/1797752070-contact-tolerance-sim から devin/1797697929-closed-loop-braking へ
- [70 feat(sim): add head retention limit comparison](https://github.com/ai-shizu/aida-host-robot/pull/70)　devin/1766220000-head-retention-limits から devin/1797697929-closed-loop-braking へ
- [69 feat(sim): 50mm固定機構パラメータをML探索](https://github.com/ai-shizu/aida-host-robot/pull/69)　devin/1797756984-mechanism-closed-loop-search から devin/1797697929-closed-loop-braking へ
- [68 feat(cad): 電源キャリアを非共締め4点固定へ修正](https://github.com/ai-shizu/aida-host-robot/pull/68)　devin/1797703333-power-carrier-mount から devin/1796834816-body-electronics-brackets へ
- [67 feat(sim): 実機信号の停止制御を検証](https://github.com/ai-shizu/aida-host-robot/pull/67)　devin/1797697929-closed-loop-braking から devin/1797691315-two-wheel-ml-optimization へ
- [66 feat(sim): ML探索による2輪構成提案を追加](https://github.com/ai-shizu/aida-host-robot/pull/66)　devin/1797691315-two-wheel-ml-optimization から devin/1797367499-smooth-inner-shell-comparison へ
- [65 feat(sim): 滑らかな内球面接触との比較検証を追加](https://github.com/ai-shizu/aida-host-robot/pull/65)　devin/1797367499-smooth-inner-shell-comparison から devin/1797357819-correct-contact-model へ
- [64 fix(sim): 差速車輪とマスト接触をCAD包絡へ修正](https://github.com/ai-shizu/aida-host-robot/pull/64)　devin/1797357819-correct-contact-model から devin/1797350406-diff-drive-control-stabilization へ
- [63 fix(control): 差速の起動停止へx傾き速度減衰を追加](https://github.com/ai-shizu/aida-host-robot/pull/63)　devin/1797350406-diff-drive-control-stabilization から devin/1797344521-head-retention-validation へ
- [62 fix(body): enforce tls certificate validity](https://github.com/ai-shizu/aida-host-robot/pull/62)　devin/1797351299-body-tls-time から devin/1797085637-body-audio-network へ
- [61 fix(sim): 差速の頭部保持と停止を接触物理で再検証する](https://github.com/ai-shizu/aida-host-robot/pull/61)　devin/1797344521-head-retention-validation から devin/1797000000-diff-traction-validation へ
- [59 feat(body): receive speech audio over websocket](https://github.com/ai-shizu/aida-host-robot/pull/59)　devin/1797085637-body-audio-network から devin/1797085637-body-audio-playback へ
- [58 docs: integrate final one-unit purchase list](https://github.com/ai-shizu/aida-host-robot/pull/58)　devin/1797140000-final-purchase-integration から main へ
- [57 feat(head): stream microphone audio to server](https://github.com/ai-shizu/aida-host-robot/pull/57)　devin/1797085391-head-audio-stream から devin/1796970000-production-wiring-firmware へ
- [55 feat(server): add audio ingress for test audio](https://github.com/ai-shizu/aida-host-robot/pull/55)　devin/1797085391-audio-ingest-server から main へ
- [54 feat(body): validate and play speech streams](https://github.com/ai-shizu/aida-host-robot/pull/54)　devin/1797085637-body-audio-playback から devin/1796970000-production-wiring-firmware へ
- [53 feat(body): 首振りサーボ出力を本番配線へ接続](https://github.com/ai-shizu/aida-host-robot/pull/53)　devin/1797086497-neck-servo-esp32-output から devin/1797085588-neck-servo-motion-core へ
- [52 feat(server): add body audio transfer contract](https://github.com/ai-shizu/aida-host-robot/pull/52)　devin/1797085783-body-audio-transfer から main へ
- [51 feat(sim): 差速の前進方向と持続駆動を接触物理で検証する](https://github.com/ai-shizu/aida-host-robot/pull/51)　devin/1797000000-diff-traction-validation から devin/1796808673-selectable-drive-layouts へ
- [50 feat(body): 首振りサーボの指令モデルを追加](https://github.com/ai-shizu/aida-host-robot/pull/50)　devin/1797085588-neck-servo-motion-core から devin/1796970000-production-wiring-firmware へ
- [49 firmware: align production wiring pinout](https://github.com/ai-shizu/aida-host-robot/pull/49)　devin/1796970000-production-wiring-firmware から devin/1796808673-selectable-drive-layouts へ
- [48 feat(cad): 本体音声ブラケットと音抜きベント図面を追加する](https://github.com/ai-shizu/aida-host-robot/pull/48)　devin/1796834816-body-electronics-brackets から devin/1796555676-diff-drive-cad へ
- [46 feat(body): 2輪差動ドライブレイアウトをクロス4輪と選択可能にする](https://github.com/ai-shizu/aida-host-robot/pull/46)　devin/1796808673-selectable-drive-layouts から main へ
- [34 本番2輪差速ドライブユニットのCADを追加](https://github.com/ai-shizu/aida-host-robot/pull/34)　devin/1796555676-diff-drive-cad から main へ
