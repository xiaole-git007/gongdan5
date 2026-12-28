"""从 03-1 导入已固定的 PCB 分组测试清单及公开卡片尺寸参考。仅首次整理需要。"""
import csv
from hashlib import sha256
import json
from pathlib import Path
import sys

v = Path(sys.argv[1])
here = Path(__file__).resolve().parent
(here / "media").mkdir(exist_ok=True)
samples = []


def copy(p):
    dest = here / "media" / p.name
    raw = p.read_bytes()
    dest.write_bytes(raw)
    return {"file": dest.name, "sha256": sha256(raw).hexdigest()}


gold = (v / "tests/golden/manifest.jsonl").read_text("utf8").splitlines()
rows = [x for x in map(json.loads, gold) if x["dataset_id"] == "D01"]
groups = {x["source"].split("/")[0] for x in rows}
others = [x for x in json.loads((v / "datasets/D01.json").read_text("utf8")) if x["split"] != "test"]
assert not groups.intersection(x["source"].split("/")[0] for x in others)
assert len(rows) == 140 and all(x["split"] == "test" for x in rows)
for x in rows:
    samples.append(dict(**copy(v / x["input_path"]), group=x["source"].split("/")[0],
                        source=x["source"], boxes=x["ground_truth"]["boxes"]))
assert len(set(x["sha256"] for x in samples)) == len(rows)
m = v / "datasets/measurement"
ref = list(csv.DictReader((m / "ground_truth.csv").read_text("utf-8-sig").splitlines()))
rois = {x["filename"]: x["roi"] for x in json.loads((v / "docs/public_results.json").read_text("utf8"))}
cards = [dict(**copy(m / "test_images" / x["filename"]), roi=rois[x["filename"]],
              reference=float(x["actual_width_mm"])) for x in ref if x["object_name"] == "id_card"]
manifest = dict(version="QC05-aux-v1", pcb=samples, cards=cards,
                dimensions_source="saksunger/object_dimension_measurement@9e3adc7/ground_truth.csv")
(here / "manifest.json").write_bytes((json.dumps(manifest, ensure_ascii=False, indent=1) + "\n").encode())
