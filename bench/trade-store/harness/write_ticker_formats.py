import json
import resource

import tparquet as tpq

from common import B, DATA
from make_formats import CHILDREN_LOG, WRITES, run_child

DAYS = ["2026-10-26", "2018-06-13"]
READSET = DATA / "readset"


def specs_for(day: str, shortlist: dict) -> dict[str, dict]:
    codecs = tpq.ParquetFile(str(READSET / f"{day}.T256k.parquet")).metadata.codecs
    columns = {c: ("pcodec" if v[0] == "PCODEC" else "base") for c, v in codecs.items()}
    z256k = shortlist["Z256k"]["spec"]
    return {
        "S256k": {**z256k, "groups": "snap"},
        "PT": {**z256k, "groups": "ticker", "stats": ["ticker", "sip_timestamp"], "page_index": False},
        "TS256k": {**shortlist["T256k"]["spec"], "groups": "snap", "columns": columns},
    }


def main() -> None:
    shortlist = json.loads((B / "shortlist.json").read_text())
    for day in DAYS:
        for name, spec in specs_for(day, shortlist).items():
            run_child(day, name, READSET, spec, WRITES, CHILDREN_LOG)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


if __name__ == "__main__":
    main()
