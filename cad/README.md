# AIDA 内部駆動ユニット CAD

CadQueryによるパラメトリック設計です。寸法の根拠と印刷注意は `drive_unit_notes.md` を参照してください。

## 再生成

リポジトリのルートで実行します。

```bash
python3 -m venv .venv-cad
. .venv-cad/bin/activate
pip install -r cad/requirements.txt
python3 cad/generate_drive_unit.py
```

生成物:

- `output/aida_*.stl`: 印刷用STL（`aida_motor_pod` は4個印刷）
- `output/aida_*.step`: 個別部品STEP
- `output/aida_drive_unit_assembly.step`: 組立STEP
- `output/aida_drive_unit_assembly.3dm`: Rhino用メッシュアセンブリ
- `output/validation.json`: watertight、単一ソリッド、球内クリアランス、参照部品との干渉検証
- `renders/aida_drive_unit_*.png`: 組立レンダリング
- `drive_unit_notes.md`: 主要寸法、印刷・組立注意、検証結果(再生成で上書き)

NUOLUX球の実測内径に合わせるときは `generate_drive_unit.py` の `sphere_outer_diameter` / `shell_thickness` を変更して再生成してください。±2mmまでならホイールポッドのスロットでも調整できます。
