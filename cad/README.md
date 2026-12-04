# AIDA CAD

CadQueryによる内部駆動ユニットと磁気ヘッドのパラメトリック設計です。寸法の根拠と印刷注意は `drive_unit_notes.md` / `head_notes.md` を参照してください。

## 再生成

リポジトリのルートで実行します。

```bash
# Debian/Ubuntuでは gmsh のために先に `sudo apt-get install -y libglu1-mesa`
python3 -m venv .venv-cad
. .venv-cad/bin/activate
pip install -r cad/requirements.txt
python3 cad/generate_drive_unit.py
python3 cad/generate_head_parts.py
```

生成物:

- `output/aida_*.stl`: 印刷用STL（`aida_motor_pod` は4個印刷）
- `output/aida_*.step`: 個別部品STEP
- `output/aida_drive_unit_assembly.step` / `aida_production_head_assembly.step`: 組立STEP
- `output/aida_drive_unit_assembly.3dm` / `aida_*head*_assembly.3dm`: Rhino用メッシュアセンブリ
- `output/validation.json` / `head_validation.json`: watertight、単一ソリッド、球内クリアランス、参照部品との干渉検証
- `renders/aida_*.png`: 組立レンダリング
- `drive_unit_notes.md` / `head_notes.md`: 主要寸法、印刷・組立注意、検証結果(再生成で上書き)

NUOLUX球の実測内径に合わせるときは `generate_drive_unit.py` の `sphere_outer_diameter` / `shell_thickness` を変更して再生成してください。±2mmまでならホイールポッドのスロットでも調整できます。頭部の主要寸法・重量 budget は `head_notes.md` を参照してください。
