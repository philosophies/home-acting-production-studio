"""Download CC0 assets from Poly Haven (polyhaven.com, all assets CC0) into sets/assets/polyhaven/<id>/.

    python fetch_assets.py [--dry-run] id[:res] ...        e.g.  laminate_floor_02:2k  residential_garden:4k

Textures get diffuse / roughness / normal (GL) JPGs, models get their glTF with its textures, HDRIs the .hdr.
Writes sources.json in the assets folder (asset, url, license, files) so the origin of every file is on record.
Only image and glTF files are written; nothing downloaded is ever executed.
"""
import json, os, sys, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DST = os.path.join(HERE, "assets", "polyhaven")
UA = {"User-Agent": "vp-set-builder"}
OK_EXT = (".jpg", ".png", ".hdr", ".exr", ".gltf", ".bin")


def get(url):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60).read()


def plan(asset, res):
    info = json.loads(get(f"https://api.polyhaven.com/info/{asset}"))
    files = json.loads(get(f"https://api.polyhaven.com/files/{asset}"))
    out = []  # (relative path, url, size)
    if "hdri" in files:
        f = files["hdri"][res]["hdr"]
        out.append((f"{asset}_{res}.hdr", f["url"], f["size"]))
    elif "gltf" in files:
        g = files["gltf"][res]["gltf"]
        out.append((os.path.basename(g["url"]), g["url"], g["size"]))
        for rel, f in g.get("include", {}).items():
            out.append((rel, f["url"], f["size"]))
    else:
        for key in ("Diffuse", "Rough", "nor_gl", "AO"):
            if key in files:
                f = files[key][res]["jpg"]
                out.append((os.path.basename(f["url"]), f["url"], f["size"]))
    return info, out


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    dry = "--dry-run" in sys.argv
    srcf = os.path.join(DST, "sources.json")
    sources = json.load(open(srcf)) if os.path.exists(srcf) else {}
    total = 0
    for spec in args:
        asset, _, res = spec.partition(":")
        info, files = plan(asset, res or "1k")
        size = sum(s for _, _, s in files)
        total += size
        print(f"{asset:32s} {res or '1k':3s} {len(files):2d} files {size / 1e6:6.1f} MB  ({info.get('name')}, by {', '.join(info.get('authors', {}))})")
        if dry:
            continue
        d = os.path.join(DST, asset)
        for rel, url, _ in files:
            p = os.path.normpath(os.path.join(d, rel))
            if not p.startswith(d) or not p.lower().endswith(OK_EXT):
                sys.exit(f"refusing unexpected file {rel}")
            if os.path.exists(p):
                continue
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(get(url))
        sources[asset] = {"source": f"https://polyhaven.com/a/{asset}", "license": "CC0 1.0", "res": res or "1k",
                          "authors": list(info.get("authors", {})), "files": [r for r, _, _ in files]}
    print(f"total {total / 1e6:.1f} MB" + ("  (dry run, nothing downloaded)" if dry else ""))
    if not dry:
        os.makedirs(DST, exist_ok=True)
        json.dump(sources, open(srcf, "w"), indent=1)


if __name__ == "__main__":
    main()
