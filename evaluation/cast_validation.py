import argparse, runpy, os, sys, json, base64
from pathlib import Path
from freeze import ROOT, EVAL, dump
import cv2
import numpy as np


def score(f, raw):
    return f({"kind": "cast", "image": base64.b64encode(raw), "measure": {}})["score"]


def compare(vision, out):
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    out.parent.mkdir(parents=True, exist_ok=True)
    os.environ["YOLO_CONFIG_DIR"] = str(out.parent)
    f = runpy.run_path("services/visual-service/main.py")["predict"]
    ret = []
    for r in json.loads((vision / "datasets/D03.json").read_text(encoding="utf8")):
        if r["split"] != "val":
            continue
        img = (vision / r["input_path"]).read_bytes()
        a = cv2.imdecode(np.frombuffer(img, np.uint8), 1)
        ret.append(
            dict(
                id=r["case_id"],
                label=r["ground_truth"]["y"],
                score=score(f, img),
                flip=score(f, cv2.imencode(".png", cv2.flip(a, 1))[1]),
            )
        )
        if len(ret) % 200 == 0:
            print(len(ret), flush=True)
    dump(out, ret)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("vision", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "runtime/cast_valid.json")
    args = parser.parse_args()
    compare(args.vision.resolve(), args.out.resolve())
