"""D11 steps 2-3 and step 5 of summarize.decide on hand-built walls and sizes."""

import os
import sys
import tempfile
from pathlib import Path

# summarize loads DATA's writes.jsonl and results.jsonl on import: an empty DATA of its own.
os.environ["DATA"] = tempfile.mkdtemp()
for name in ("writes.jsonl", "results.jsonl"):
    (Path(os.environ["DATA"]) / name).touch()
sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize import FMTS, TPQ_FMTS, decide  # noqa: E402

RSS = ["1M"]


def run(walls: dict, sizes: dict, fmts=None, write_s=None):
    fmts = fmts or list(walls)
    write_s = write_s or {f: 60.0 for f in fmts}
    rs_star = {f: "1M" for f in fmts}
    _, eligible, tied, chosen = decide(lambda f, r, q: walls[f][q], fmts, RSS, None, sizes, write_s, rs_star)
    return eligible, tied, chosen


def w(full: float, cols3: float, t10: float) -> dict:
    return {"full": full, "cols3": cols3, "tickers10": t10}


# (a) two eligible formats within TICKERS_TIE on tickers10: the smaller wins although it is slower.
eligible, tied, chosen = run({"A": w(10, 5, 2.0), "B": w(10, 5, 2.15)}, {"A": 1000, "B": 990})
assert tied == ["A", "B"] and chosen == "B", (tied, chosen)

# (b) fastest on tickers10 but more than SIZE_SLACK over the floor: not eligible.
eligible, tied, chosen = run({"A": w(10, 5, 1.0), "B": w(10, 5, 3.0)}, {"A": 1060, "B": 1000})
assert eligible == ["B"] and chosen == "B", (eligible, chosen)

# (c) both tparquet formats pass speed and set the floor; step 5 chooses among the other five.
sizes = {"base": 2020, "Z": 1327, "Z256k": 1328, "T256k": 1142, "S256k": 1330, "PT": 1354, "TS256k": 1142}
walls = {f: w(10, 5, 2.0) for f in FMTS}
walls["PT"] = w(10, 5, 1.0)
walls["base"] = w(11, 6, 2.5)
eligible, tied, chosen = run(walls, sizes, FMTS)
assert set(eligible) == TPQ_FMTS and chosen in TPQ_FMTS, (eligible, chosen)
no_tpq = [f for f in FMTS if f not in TPQ_FMTS]
assert len(no_tpq) == 5
eligible, tied, chosen = run(walls, sizes, no_tpq)
assert set(eligible) == {"Z", "Z256k", "S256k", "PT"} and tied == ["PT"] and chosen == "PT", (eligible, tied, chosen)

# (d) a format failing FULL_SLACK does not set the size floor.
eligible, tied, chosen = run({"A": w(10, 5, 2.0), "B": w(10, 5, 2.0), "tiny": w(20, 5, 2.0)}, {"A": 1000, "B": 1040, "tiny": 500})
assert eligible == ["A", "B"] and chosen == "A", (eligible, chosen)

print("OK")
