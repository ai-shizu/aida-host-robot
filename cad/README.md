# AIDA CAD

CadQueryによる内部駆動ユニットと磁気ヘッドのパラメトリック設計です。寸法の根拠と印刷注意は `drive_unit_notes.md` / `head_notes.md` を参照してください。

## 再生成

リポジトリのルートで実行します。

```bash
# Debian/Ubuntuでは gmsh のために先に `sudo apt-get install -y libglu1-mesa`
python3 -m venv .venv-cad
. .venv-cad/bin/activate
pip install -r cad/requirements.txt
python3 cad/generate_drive_unit.py        # 12/14初回転がし用4輪クロスオムニ（非本番）
python3 cad/generate_diff_drive_unit.py   # 本番候補2輪差速
python3 cad/generate_head_parts.py
PYOPENGL_PLATFORM=egl python3 cad/generate_head_concepts.py
```

`generate_head_parts.py` の本番コスメティックシェルは、オーナーが選択した概念A（劇中ドーム）をLCDなし平滑面仕様へ更新したものです。`generate_head_concepts.py` はAを本番形状の参照出力として再生成しつつ、B/C/Dを同じ平滑面方針の比較記録として残します。B/C/Dは最終マイクダクトを持つ本番コアへは装着できないアーカイブ形状なので、印刷・組立には使わないでください。GPU/ディスプレイのない環境では `PYOPENGL_PLATFORM=egl` が必要です。

生成物:

- `output/aida_*.stl`: 印刷用STL（`aida_motor_pod` は4個印刷）
- `output/aida_*.step`: 個別部品STEP
- `output/aida_drive_unit_assembly.step` / `aida_diff_drive_unit_assembly.step` / `aida_production_head_assembly.step`: 組立STEP
- `output/aida_drive_unit_assembly.3dm` / `aida_diff_drive_unit_assembly.3dm` / `aida_*head*_assembly.3dm`: Rhino用メッシュアセンブリ
- `output/validation.json` / `diff_drive_validation.json` / `head_validation.json`: watertight、単一ソリッド、球内クリアランス、参照部品との干渉検証
- `renders/aida_*.png`: 組立レンダリング
- `output/concepts/aida_head_concept_canon_{front,rear}.stl` / `.step`: 概念A=本番形状のfront/rear分割印刷部品。B/C/Dの同名ファイルは選択前アーカイブで、最終コアには使えません
- `output/concepts/head_concept_validation.json`: 各案のwatertight、推定質量、既存コア・参照部品との干渉検証。B/C/Dのinterference failureはアーカイブ形状であることを示します
- `renders/concepts/aida_head_concept_comparison.png`: オーナー選択用の4案比較画像
- `drive_unit_notes.md` / `head_notes.md`: 主要寸法、印刷・組立注意、検証結果(再生成で上書き)

NUOLUX球の実測内径に合わせるときは非本番の `generate_drive_unit.py` の `sphere_outer_diameter` / `shell_thickness` を変更して再生成してください。±2mmまでならホイールポッドのスロットでも調整できます。頭部の主要寸法・重量 budget は `head_notes.md` を参照してください。
