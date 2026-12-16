#!/usr/bin/env python3
"""Re-apply the crop bundles on top of the current repo data without losing keys.

The data agent's deploy commits a full snapshot of data/*.json and deletes files it
does not have, so crop bundles must be merged back in rather than dropped in.
"""
import json
import os
import shutil
import sys

ROOT = "/tmp/w/alawfaar"
BUNDLES = ["/tmp/bundle2", "/tmp/bundle3"]  # kazyon-2596 v2, hypernasr-445805


def unwrap(doc, key):
    if isinstance(doc, dict) and isinstance(doc.get(key), dict):
        return doc[key]
    return doc


def read(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


images = unwrap(read(ROOT + "/data/images.json"), "images")
dims = unwrap(read(ROOT + "/data/imgdims.json"), "dims")
crops_doc = read(ROOT + "/data/crops.json")
crops = unwrap(crops_doc, "crops")
base = {"images": len(images), "dims": len(dims), "crops": len(crops)}
print("repo base:", base)

copied = 0
for b in BUNDLES:
    b_images = unwrap(read(b + "/site/data/images.json"), "images")
    b_dims = unwrap(read(b + "/site/data/imgdims.json"), "dims")
    b_crops_doc = read(b + "/site/data/crops.json")
    b_crops = unwrap(b_crops_doc, "crops")
    images.update(b_images)
    dims.update(b_dims)
    crops.update(b_crops)
    offer_dir = b + "/site/assets/offers"
    for name in os.listdir(offer_dir):
        shutil.copy2(os.path.join(offer_dir, name), ROOT + "/assets/offers/" + name)
        copied += 1
    print("%s: images+%d dims+%d crops+%d files=%d"
          % (b, len(b_images), len(b_dims), len(b_crops), len(os.listdir(offer_dir))))

json.dump(images, open(ROOT + "/data/images.json", "w"), ensure_ascii=False,
          separators=(",", ":"))
json.dump(dims, open(ROOT + "/data/imgdims.json", "w"), ensure_ascii=False,
          separators=(",", ":"))
out = dict(crops_doc)
out["crops"] = crops
out["count"] = len(crops)
json.dump(out, open(ROOT + "/data/crops.json", "w"), ensure_ascii=False,
          separators=(",", ":"))

print("merged: images=%d dims=%d crops=%d files_copied=%d"
      % (len(images), len(dims), len(crops), copied))
print("ka2596 keys:", len([k for k in images if k.startswith("ka2596")]))
print("hy445805 keys:", len([k for k in images if k.startswith("hy445805")]))
