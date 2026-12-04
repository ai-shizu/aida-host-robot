# aida-host-robot

自主プロジェクト演習2026「AIDA」: 初対面の二人のテーブルを転がるBB-8式ホストロボット(クロス型4輪駆動+磁気結合ヘッド)。設計資料・制御コード・実測ログの開発基盤です。

## サーバー判断層

`src/aida_server/` に LLMファシリテーターと高速判断LLM Jev の初期実装があります。

- 話題供給、共通点ハンター、盛り上がり時の「引く」判断
- 応答2秒以内を目標にしたレイテンシ計測とベンチマーク
- ASRキーワード検知入力、小声TTS向け発話計画
- 顔の向きを保った接近・退避、その場旋回による頭の舵取りを表すBB-8動作コマンド
- 同意前提・削除可能な参加者メモリ

セットアップとAPIは [docs/server-decision-layer.md](docs/server-decision-layer.md) を参照してください。

```bash
pip install -e '.[dev]'
pytest -q
aida-server --port 8000
aida-jev-benchmark --iterations 30
```

## 設計資料

- `build_pdf.py`: 詳細スケッチ提出用PDFを生成
- `make_diagram2.py`: システム構成図 `png/system_diagram.png` を生成
