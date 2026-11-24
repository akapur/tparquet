import json
import resource
import shutil
import sys
from pathlib import Path

from common import B, DATA
from make_formats import _pa, CHILDREN_LOG, OUT, WRITES, run_child

DAYS = ["2026-10-26", "2018-06-13"]
DAY_RULE = "2026-10-26"
WRITE_MAX_S = 1200
READSET = DATA / "readset"
V1_LOG = DATA / "logs" / "writes.shortlist-v1.jsonl"
SELECT_JSON = B / "select.json"
TIE_REL = 0.01
TIE_ABS = 100_000
TIE_ORDER = ["dict", "plain", "bss", "delta"]
SHORTLIST_CHILDREN_LOG = CHILDREN_LOG.with_name("shortlist.children.log")


def load_rows() -> dict[str, dict]:
    rows = {}
    for line in WRITES.read_text().splitlines():
        d = json.loads(line)
        if d["day"] == DAY_RULE and d["name"] not in ("Z", "Z256k", "T256k"):
            rows[d["name"]] = d
    for line in V1_LOG.read_text().splitlines():
        d = json.loads(line)
        if d["day"] == DAY_RULE and d["name"] == "Z256k":
            rows["Z256k_v1"] = d
    return rows


SOURCES = {
    "": {"dict": "z9o", "plain": "z9o_tdict", "delta": "z9o_delta_all", "bss": "z9o_bss_all"},
    "_256k": {"dict": "z9o_256k", "plain": "z9o_tdict_256k", "delta": "z9o_delta_all_256k", "bss": "z9o_bss_all_256k"},
}
PARQUET_ENCODING = {
    "plain": {"default": "PLAIN"},
    "delta": {"default": "DELTA_BINARY_PACKED", "ticker": "DELTA_BYTE_ARRAY"},
    "bss": {"default": "BYTE_STREAM_SPLIT", "ticker": "DELTA_LENGTH_BYTE_ARRAY"},
}


def select_columns(rows: dict, suffix: str) -> tuple[dict, dict]:
    src = {k: rows[v]["col_bytes"] for k, v in SOURCES[suffix].items()}
    table, encodings = {}, {}
    for col in src["dict"]:
        if col == "trade_through_exempt_flag":
            continue
        bytes_by_enc = {e: src[e][col] for e in TIE_ORDER if not (e == "plain" and col == "ticker")}
        best = min(bytes_by_enc.values())
        limit = best + max(TIE_REL * best, TIE_ABS)
        choice = next(e for e in TIE_ORDER if e in bytes_by_enc and bytes_by_enc[e] <= limit)
        table[col] = {"bytes": bytes_by_enc, "min": best, "choice": choice}
        if choice != "dict":
            enc = PARQUET_ENCODING[choice]
            encodings[col] = enc.get(col, enc["default"])
    return table, encodings


def select_main() -> None:
    rows = load_rows()
    out = {}
    for suffix, name in (("", "zsel"), ("_256k", "zsel_256k")):
        table, encodings = select_columns(rows, suffix)
        spec = _pa(rg=1048576 if not suffix else 262144, encodings=encodings)
        out[name] = {"columns": table, "spec": spec}
    SELECT_JSON.write_text(json.dumps(out, indent=2))
    for day in DAYS:
        for name in ("zsel", "zsel_256k"):
            run_child(day, name, OUT, out[name]["spec"], WRITES, SHORTLIST_CHILDREN_LOG)
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


def compare(rows: dict, variant: str, root: str, write_clause: bool = True) -> dict:
    v, r = rows[variant], rows[root]
    size_ok = v["size"] <= 0.99 * r["size"]
    decode_ok = v["decode"] <= 1.10 * r["decode"]
    write_ok = v["write_s"] <= (1.25 * r["write_s"] if write_clause else WRITE_MAX_S)
    return {
        "variant": variant,
        "root": root,
        "size": v["size"],
        "root_size": r["size"],
        "decode": v["decode"],
        "root_decode": r["decode"],
        "write_s": v["write_s"],
        "root_write_s": r["write_s"],
        "size_ok": size_ok,
        "decode_ok": decode_ok,
        "write_ok": write_ok,
        "passed": size_ok and decode_ok and write_ok,
    }


def chosen_pa(rows: dict, sel_name: str, delta_name: str, root_name: str) -> tuple[dict, dict, dict]:
    sel = compare(rows, sel_name, delta_name, write_clause=False)
    if sel["passed"]:
        return dict(rows[sel_name]["spec"]), sel, {}
    if sel["size_ok"] and sel["write_ok"] and not sel["decode_ok"]:
        raise SystemExit(f"STOP: {sel_name} fails only the decode clause: {sel}")
    delta = compare(rows, delta_name, root_name)
    return dict(rows[delta_name if delta["passed"] else root_name]["spec"]), sel, {"fallback": delta}


def decide(rows: dict) -> dict:
    sel_cols = json.loads(SELECT_JSON.read_text())
    z, z_sel, z_fb = chosen_pa(rows, "zsel", "z9o_delta", "z9o")
    knobs = {
        "pg8m": compare(rows, "z9o_pg8m", "z9o"),
        "nopi": compare(rows, "z9o_nopi", "z9o"),
        "level15": compare(rows, "z15o", "z9o", write_clause=False),
    }
    if knobs["pg8m"]["passed"]:
        z["page"] = rows["z9o_pg8m"]["spec"]["page"]
        z["max_rows"] = rows["z9o_pg8m"]["spec"]["max_rows"]
    if knobs["nopi"]["passed"]:
        z["page_index"] = False
    if knobs["level15"]["passed"]:
        z["level"] = 15

    z256, z256_sel, z256_fb = chosen_pa(rows, "zsel_256k", "Z256k_v1", "z9o_256k")
    for k in ("page", "max_rows", "page_index", "level"):
        if k in z:
            z256[k] = z[k]

    tknobs = {
        "pg64k": compare(rows, "tpq_256k_pg64k", "tpq_256k"),
        "pg256k": compare(rows, "tpq_256k_pg256k", "tpq_256k"),
        "tdict": compare(rows, "tpq_256k_tdict", "tpq_256k"),
        "chunkstats": compare(rows, "tpq_256k_chunkstats", "tpq_256k"),
    }
    t = dict(rows["tpq_256k"]["spec"])
    passing = [k for k in ("pg64k", "pg256k") if tknobs[k]["passed"]]
    if passing:
        best = min(passing, key=lambda k: tknobs[k]["size"])
        best_spec = rows[tknobs[best]["variant"]]["spec"]
        t["page_rows"] = best_spec["page_rows"]
        t["page_bytes"] = best_spec["page_bytes"]
    if tknobs["tdict"]["passed"]:
        t["dict"] = rows["tpq_256k_tdict"]["spec"]["dict"]
    if tknobs["chunkstats"]["passed"]:
        t["stats"] = rows["tpq_256k_chunkstats"]["spec"]["stats"]
    return {
        "Z": {"spec": z, "zsel_vs_z9o_delta": z_sel, **z_fb, "knobs": knobs, "columns": sel_cols["zsel"]["columns"]},
        "Z256k": {"spec": z256, "zsel_vs_Z256k_v1": z256_sel, **z256_fb, "columns": sel_cols["zsel_256k"]["columns"]},
        "T256k": {"spec": t, "knobs": tknobs},
    }


def main() -> None:
    result = decide(load_rows())
    (B / "shortlist.json").write_text(json.dumps(result, indent=2))
    READSET.mkdir(exist_ok=True)
    for day in DAYS:
        for name in ("Z", "Z256k", "T256k"):
            run_child(day, name, READSET, result[name]["spec"], WRITES, SHORTLIST_CHILDREN_LOG)
        shutil.copy(DATA / "fmt" / f"{day}.base.parquet", READSET / f"{day}.base.parquet")
    print("PEAK_RSS_KIB", resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--select"]:
        select_main()
    else:
        main()
