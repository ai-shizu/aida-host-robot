# 3D print status on 2026-12-22

## 結論

本番印刷セット全体は未確定です。頭部外装の形状だけは確定しています。本体は電源キャリア実装と実測確認が残っているため、本番用として印刷開始しないでください。

## 確定している部分

頭部コスメティックシェルは概念Aです。front/rearの2分割です。B/C/Dはアーカイブ形状で、最終マイクダクトを持つコアへ合わないため印刷しません。

頭部の現在候補は `cad-head-main/production-candidate/` の4個です。

| file | count | material and setting |
| --- | ---: | --- |
| `aida_head_core_m15x3.stl` | 1 | PETG、3 walls、10〜15% infill |
| `aida_head_core_rear_cover.stl` | 1 | PETG、3 walls、10〜15% infill |
| `aida_head_cosmetic_front.stl` | 1 | LW-PLA、2〜3 walls、infill 0% |
| `aida_head_cosmetic_rear.stl` | 1 | LW-PLA、2〜3 walls、infill 0% |

`cad-head-main/test-only/` の3個は保持試験用ダミーです。本番セットではありません。

## 本体の現在候補

本体は2輪差速、首振りマスト、磁気結合ヘッドです。候補は5個です。

| file | count | material and setting |
| --- | ---: | --- |
| `aida_diff_upper_frame.stl` | 1 | PETG、40%以上 |
| `aida_diff_lower_chassis.stl` | 1 | PETG、60%以上、3層以上の壁 |
| `aida_diff_mast_servo_shaft.stl` | 1 | PETG、60%以上 |
| `aida_diff_mast_horn_coupler.stl` | 1 | PETG、60%以上 |
| `aida_diff_mast_cap_m15x3.stl` | 1 | PETG、40%以上 |

2つのvariantを保存しています。

1. `mechanical/body-pr74-current/` はPR74 headのtracked outputです。従来電源キャリアレイアウト側です。
2. `mechanical/body-dual-d30-validation-only/` はdual-D30検証outputです。購入判断に近い側ですが、ソース文書には検証専用で、採用・印刷・マージは保留と明記されています。

したがって、どちらも本番印刷確定版ではありません。

## 印刷してはいけないもの

`origin/main` の `cad/output` にある `aida_motor_frame`、`aida_motor_pod`、`aida_keel_battery_tray`、`aida_mast_m15x3`、`aida_mast_m20x5` は旧4輪設計です。現行の本体生産候補として印刷しないでください。

## 残っている実測ゲート

- ILF-18ヒューズとXT30の実寸と配置
- 磁石実寸、接着厚、ポケット突出、球殻非接触
- ピンヘッダ実寸、はんだ盛り、ねじ頭、印刷ボス位置
- 車輪1回転での実測最小隙間
- M2ボスの割れ、白化、層間剥離、挿入トルク
- 頭部実重量、DTP502035の充電と放電、カメラduty cycle

## 判断

頭部外装だけなら形状は確定です。ただし本番セットとしての印刷承認ではありません。到着部品を実測し、dual-D30案を採用するか判断し、PR70からPR74とpurchase branchを統合してから本体を印刷してください。
