"""Roll out DATA TRACE over the last published snapshot without refreshing any forecasts."""
import hashlib
import json
import sys
import tarfile
from pathlib import Path


def retain(archive, output):
    # Public Pages run 49553237417 (18d10af), before the first DATA TRACE release.
    digest = "0a10c8e14e8266fcf2872b1a0c27d1fca4fd45a0d48d03107938aeff40ab090b"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("Unexpected Pages snapshot")
    with tarfile.open(archive) as bundle:
        files = {path.name: bundle.extractfile(m).read() for m in bundle
                 if m.isfile() and (path := Path(m.name)).parent == Path("data")}
    if len(files) != 16:
        raise ValueError("Incomplete Pages snapshot")
    current = json.loads((output / "latest.json").read_bytes())
    published = json.loads(files["latest.json"])
    for field in ("base_date", "prev_date", "prev_close", "spot", "change", "change_pct"):
        if current[field] != published[field]:
            raise ValueError(f"Cannot reuse previous snapshot: {field}")
    # Keep the actual published values and all forecast distributions byte-for-byte.
    old = published["definition"].encode()
    files["latest.json"] = files["latest.json"].replace(old, current["definition"].encode(), 1)
    published["definition"] = current["definition"]
    if json.loads(files["latest.json"]) != published:
        raise ValueError("Unexpected difference in headline data")
    for name, content in files.items():
        (output / name).write_bytes(content)
    print("Retained all 16 published datasets; only the ECOS definition was clarified")


if __name__ == "__main__":
    retain(Path(sys.argv[1]), Path(sys.argv[2]))
