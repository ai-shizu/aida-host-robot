# 朝レビュー・PR 準備チェックリスト（2026-12-24 夜間 sprint）

2026-12-24 の夜間に進めた branch stack を、朝に owner がレビューして PR に分けるための一覧です。
**この stack のどの branch についても PR は作成しておらず、merge もしていません。`main`（`2e8158c`）は変更していません。** PR を作るかどうか、どの順で出すかは owner が決めてください。

## branch stack

各 branch は 1 つ前の branch の先端から分岐した一直線の stack です。

| # | branch | 先端 | 主な内容 |
| ---: | --- | --- | --- |
| 基準 | `devin/20261223-bb8-head-no-display`（PR #76） | `84a3a86` | LCD-less smooth head |
| 1 | `aida/20261223-progress-and-integration-plan` | `24ed6b6` | server → body serial bridge、進捗トラッカー |
| 2 | `aida/20261223-sprint2-no-tof-and-neck-servo` | `de3db90` | no-ToF 1/18 mode、software safety guard、首振りサーボ統合 |
| 3 | `aida/20261224-sprint3-bridge-servo-and-e2e-demo` | `39b6825` | bridge の SERVO / bound latch 対応、E2E demo runner |
| 4 | `aida/20261224-sprint4-hardware-bringup-and-polish` | `9c19904` | offline bring-up preflight（`bringup_preflight.py`） |
| 5 | `aida/20261224-sprint5-live-ws-client` | `88e945e` | operator PC live WebSocket client、mock WS server |
| 6 | `aida/20261224-sprint6-preflight-and-runbook` | `a304c7f` | operator PC preflight、卓上 demo runbook |
| 7 | `aida/20261224-sprint7-audio-tts-pipeline` | `344615c` | 音声入力 → ASR → 判断 → TTS の土台 |
| 8 | `aida/20261224-sprint8-head-audio-ingest-and-pr-checklist` | この文書を含む commit | 頭部 PDM 音声フレーム形式と受信、このチェックリスト |

### `main` との関係（注意）

- stack の基準 `84a3a86` は PR #76 の branch 上にあります。PR #76 は open で、base は `devin/20261222-production-purchase-decision`（PR #75、open）、その base は `devin/1797140000-final-purchase-integration`（PR #58、open、base `main`）です。
- `main`（`2e8158c`）は stack の祖先ではありません。`main` と stack の merge-base は `352df3e` で、`main` にはその後 `f5855e5` と `2e8158c`（PR #56 の merge）があります。
- そのため、stack をそのまま `main` 向けの PR にすると PR #58 / #75 / #76 の差分も混ざります。PR #76 の branch を base にした stacked PR にするか、上流 PR の merge を待つかを先に決める必要があります。

## 変更範囲（`84a3a86` から Sprint 7 先端 `344615c` まで）

45 files changed, 10877 insertions(+), 43 deletions(-)。Sprint 8 の追加分は下の「Sprint 8 の検証」を参照してください。

## 検証状況

Sprint 8 branch で次をすべて実行し、すべて PASS しました（詳細は `docs/dev-progress.md` の Sprint 8）。

| 確認 | 結果 |
| --- | --- |
| `ruff check src tests scripts` | PASS |
| `pytest -o addopts='' -q` | 297 passed, 1 skipped |
| `scripts/validate_electrical_design.py` | PASS |
| `scripts/sync_body_control_constants.py --check` | PASS（current） |
| `make -C firmware/body test` | PASS（64 件） |
| `make -C firmware/body test-sanitized` | PASS（64 件） |
| `npm test` | 19 passed |
| `npm run build` | 成功（chunk size の警告のみ） |
| `scripts/aida_head_audio_receiver.py --self-test` | PASS、exit 0 |
| `scripts/aida_preflight.py --mode mock` | PASS、exit 0 |
| `scripts/aida_demo_runner.py --mode dry-run --tts-mode mock` | exit 0 |

### オフラインで確認済み

- body firmware の no-ToF mode、software guard、首振りサーボの host test。
- serial bridge、demo runner、WS client（mock WS server と in-process server）、preflight、音声 pipeline、頭部音声受信の unit test と mock 実行。

### 実機・外部環境で未確認

- 実機 body の起動、motor / encoder / IMU / 首振りサーボの方向と符号、no-ToF guard の実動作、software travel bound の半径。
- 実機 serial、実 AIDA server（外部）への接続と認証、再接続。
- body 側 ESP-NOW peer と XIAO camera node の pairing、heartbeat、camera frame 受信。
- XIAO PDM mic の実録音、頭部からの無線音声転送（送信 firmware は未実装）、実 ASR engine、実音声合成、MAX98357A / speaker の再生。
- runbook の実機手順、頭部 battery runtime、brownout。
- head firmware（`firmware/head`）の PlatformIO build / native test は、この夜間 sprint では実行していません。

## PR 分割とレビュー順の提案

1. **上流の確認**: PR #58 → #75 → #76 の状態を確認し、stack の PR base を決める。
2. **body firmware**: Sprint 2（no-ToF、首振りサーボ）。実機に影響する変更なので、host test の内容と仮の制限値（0.5 倍、0.15 m、3000 ms）を先に見てもらう。
3. **operator PC 制御経路**: Sprint 1（serial bridge）→ Sprint 3（bridge 拡張と demo runner）→ Sprint 5（WS client）。
4. **bring-up と運用**: Sprint 4（bring-up preflight）→ Sprint 6（operator preflight と runbook）。
5. **音声**: Sprint 7（音声 pipeline）→ Sprint 8（頭部音声受信）。

`docs/dev-progress.md` は各 sprint で更新しているため、分割する場合は各 PR に対応する節だけを入れるか、最後の PR にまとめると差分が読みやすくなります。

## レビュー時に見てほしい判断

- no-ToF guard の仮の制限値を 1/18 demo 用にどう決めるか。
- 頭部音声の transport を Wi-Fi UDP にするか（ESP-NOW は 250 byte 制限があるため 20 ms 分の音声が入らない）。
- PR を stack として出すか、まとめて 1 本にするか。
