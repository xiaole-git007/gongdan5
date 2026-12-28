"""One-time import of the complete frozen evaluation partitions, no model predictions."""

import argparse, csv, hashlib, json, io, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVAL = ROOT / "evaluation"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def csvrows(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def dump(path, obj):
    path.write_bytes((json.dumps(obj, ensure_ascii=False, indent=1) + "\n").encode())


def pcm(wav):
    with wave.open(io.BytesIO(wav)) as f:
        if (f.getframerate(), f.getnchannels(), f.getsampwidth(), f.getnframes()) != (
            16000,
            1,
            2,
            160000,
        ):
            raise ValueError("Unexpected source audio format")
        data = f.readframes(f.getnframes())
        return sha(data)


def freeze(mvp, vision, audio):
    (EVAL / "media").mkdir(exist_ok=True)
    (EVAL / "calibration").mkdir(exist_ok=True)
    files = []
    audit = []
    seen = set()

    def save(uid, raw, kind, source, y, digest):
        path = "evaluation/media/" + uid + (".wav" if kind == "audio" else ".jpg")
        (ROOT / path).write_bytes(raw)
        files.append(
            dict(
                id=uid,
                kind=kind,
                path=path,
                source=source,
                label=int(y),
                sha256=sha(raw),
                source_digest=digest,
            )
        )

    index = {
        r["case_id"]: r
        for r in json.loads((mvp / "datasets/D04.json").read_text(encoding="utf8"))
    }
    for r in csvrows(audio / "outputs/split.csv"):
        if not r["id"].startswith("D04_"):
            continue
        uid = r["id"]
        x = index[uid]
        split = {"id_00": "train", "id_02": "train", "id_04": "valid", "id_06": "test"}[
            r["condition"]
        ]
        if (
            r["split"] != split
            or r["source"] != x["source"]
            or int(r["y"]) != x["ground_truth"]["y"]
            or r["sha"] != x["sha"]
            or r["sha"] in seen
        ):
            raise ValueError(uid)
        seen.add(r["sha"])
        audit.append(dict(id=uid, split=split, kind="audio", digest=r["sha"]))
        if split != "test":
            continue
        raw = (mvp / x["input_path"]).read_bytes()
        if pcm(raw) != r["sha"]:
            raise ValueError(uid)
        save(uid, raw, "audio", r["source"], r["y"], r["sha"])
    index = {
        r["path"]: r
        for r in csvrows(vision / "datasets/split_v1.csv")
        if r["dataset"] == "D03" and r["v1"] in {"train", "val", "test"}
    }
    for x in json.loads((vision / "datasets/D03.json").read_text(encoding="utf8")):
        uid = x["case_id"]
        r = index[x["source"]]
        digest = r["image_sha256"]
        if (
            digest in seen
            or x["split"] != r["v1"]
            or r["label"] != x["ground_truth"]["type"]
        ):
            raise ValueError(uid)
        seen.add(digest)
        audit.append(dict(id=uid, split=r["v1"], kind="cast", digest=digest))
        if r["v1"] != "test":
            continue
        raw = (vision / x["input_path"]).read_bytes()
        if sha(raw) != digest:
            raise ValueError(uid)
        save(uid, raw, "cast", x["source"], x["ground_truth"]["y"], digest)
    if len(files) != 1853 or len(audit) != 11489:
        raise ValueError("Partition counts changed")
    (EVAL / "calibration/validation.csv").write_bytes(
        (audio / "outputs/validation.csv").read_bytes().replace(b"\r\n", b"\n")
    )
    dump(EVAL / "test.json", files)
    with (EVAL / "partitions.csv").open("w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, list(audit[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(audit)
    print("test.json SHA-256", sha((EVAL / "test.json").read_bytes()))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for k in ("mvp", "vision", "audio"):
        p.add_argument("--" + k, type=Path, required=True)
    freeze(**vars(p.parse_args()))
