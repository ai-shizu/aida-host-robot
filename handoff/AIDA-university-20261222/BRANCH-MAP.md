# Branch map for the university handoff

生成日: 2026-12-22 JST

git clone すると remote branch も取得できる。この時点の `refs/remotes/origin` 数は 97 です。下表は移行後に特に必要なbranchです。

| ref | head | head subject | purpose |
| --- | --- | --- | --- |
| `origin/main` | `2e8158c` | Merge pull request #56 from ai-shizu/devin/1797087316-bom-electrical-reference-fix | 最新main。頭部生産候補STLはここに入っている。本体2輪差速CADは入っていない |
| `origin/devin/20261222-aida-handoff-materials` | `a7ab684` | docs: archive AIDA bot handoff artifacts | 既存のhandoff archive。このarchiveのbase |
| `origin/devin/20261222-production-purchase-decision` | `4c45474` | docs: correct handoff presentation year | 生産購入workbookと大学向け購入手順 |
| `origin/devin/1797140000-final-purchase-integration` | `91ded52` | test: tolerate spaces in hold reference prices | purchase decision branchのbase |
| `origin/devin/1798239000-battery-xt30-verification` | `3541c31` | docs(cad): record servo resistor screw interference | PR74。最新の機械検証head。dual-D30検証を含む |
| `origin/devin/1797762136-asymmetric-power-carrier-validation` | `b14d428` | docs(cad): qualify Kapton board adhesion | PR73。dual-D30非対称電源キャリア検証 |
| `origin/devin/1797703333-power-carrier-mount` | `b73ac0a` | fix(cad): use vertical insulation acceptance | PR68。電源キャリア実装検証 |
| `origin/devin/1796834816-body-electronics-brackets` | `cb2fb3a` | fix(cad): restore electrical speaker position | PR48。本体電装ブラケット |
| `origin/devin/1796555676-diff-drive-cad` | `b2b6f92` | fix(cad): clear overinserted wheels | PR34。2輪差速CADの起点 |
| `origin/devin/1766220000-head-retention-limits` | `f69b9dd` | fix(sim): emit strict json static margins | PR70。頭部保持限界 |
| `origin/devin/1797752070-contact-tolerance-sim` | `6b7b2dc` | fix(sim): keep tolerance report data-driven | PR71。接触公差simulation |
| `origin/devin/1797759034-magnet-normal-force-isolation` | `55ca12c` | fix(sim): exclude invalid rolling comparisons | PR72。磁石法線力の分離検証 |
| `origin/devin/1797756984-mechanism-closed-loop-search` | `5b911fa` | fix(sim): reuse saved control for validation | PR69。closed-loop mechanism search |
| `origin/devin/1797697929-closed-loop-braking` | `f8d9081` | fix(sim): tolerate early-detach stationary metrics | simulation系PRの共通base付近 |
| `origin/body-communication-bridge` | `47e0fb3` | Add body motion command distribution bridge | 古いbody communication bridge。push済みだが現行生産設計ではない |

## Worktree依存の解消

Mac上のworktree配置に依存する必要はありません。大学PCでは必要なbranchへ直接 `git switch` してください。CADと購入の主要成果物はこのarchiveにも複製しています。

## 注意

`origin/main` の `cad/output` には旧4輪設計の `aida_motor_frame`、`aida_motor_pod`、`aida_keel_battery_tray`、`aida_mast_m*` が残っています。これらは現行の2輪差速生産候補ではありません。印刷候補の判定は `PRINT-STATUS.md` を先に読んでください。
