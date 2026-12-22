## Summary
同一の150mm球・質量・磁気ヘッド条件で、現行4輪クロスオムニ、Sphero型2輪差速、2軸振り子を低次数シミュレーションで比較しました。Product Engineerの制御コードには触れず、比較専用の `simulation/drive_architectures.py` と再現用 `compare_drive_architectures.py` を追加しています。

主な結果は次の通りです。

- 89mm斜め移動の平面応答: 3方式とも2.20s。差速は移動前後のヨー動作が別途必要ですが、その時間は連成接触モデルがないため未評価です
- その場90°ヨー: 差速だけ独立ヨー自由度があります。以前本文にあった `0.33s` は、車輪・球殻・シャーシ・地面接触の反作用を扱えない近似だったため撤回し、このPRでは採用しません
- 頭だけを磁気結合でヨーさせる案: 現行φ15×3mm磁石2個の標準モデルでは、磁気ヨートルク最大1.25mN·mに対しPTFE静止摩擦2.84mN·mで stuck
- 結論: 最終形は2輪差速が有力。初回転がしは発注済みクロスを継続し、振り子は非推奨

詳細は `docs/drive-architecture-comparison-2026-12-05.md` にまとめました。

## Verification
- `.venv/bin/ruff check simulation/drive_architectures.py compare_drive_architectures.py tests/test_drive_architectures.py`
- `.venv/bin/pytest -q`
- `.venv/bin/python compare_drive_architectures.py`

リポジトリ全体の `.venv/bin/ruff check .` は既存の `build_pdf.py`、`make_diagram2.py`、CAD生成コード、PlatformIOスクリプトの未解決lintで失敗します。今回の変更範囲は通過しています。
