import json
from collections import defaultdict
from pathlib import Path
from statistics import median

from common import DATA

WRITE_MAX_S = 1200
FULL_SLACK = 1.25
COLS3_SLACK = 1.5
SIZE_SLACK = 1.05
TICKERS_TIE = 1.10
RS_BAND = 1.10
NOISE_MARK = 1.5
AMP_MARK = 1.10
TPQ_ELIGIBLE = True

HERE = Path(__file__).parent
DAYS = ["2026-10-26", "2018-06-13"]
STORAGES = ["hdd", "nvme"]
FMTS = ["base", "Z", "Z256k", "T256k", "S256k", "PT", "TS256k"]
TPQ_FMTS = {"T256k", "TS256k"}
QUERIES = ["raw", "full", "cols3", "ticker1", "tickers10"]
READERS = ["os.read", "pa", "pa_nopb", "pa_coal", "pa_mem", "pl", "pl_mem", "tpq_t64", "tpq_t16", "tpq_mem"]
DECISION_QUERIES = ["full", "cols3", "ticker1", "tickers10"]
SLACKS = {"full": FULL_SLACK, "cols3": COLS3_SLACK}
COST_QUERIES = ["full", "cols3", "tickers10"]
D10_RS = {"hdd": ["4M", "1M", "512K", "256K", "128K"], "nvme": ["1M", "128K"]}
DECISION_DAY = "2026-10-26"
ENC_SHORT = {
    "DELTA_BINARY_PACKED": "DBP",
    "BYTE_STREAM_SPLIT": "BSS",
    "DELTA_BYTE_ARRAY": "DBA",
    "DELTA_LENGTH_BYTE_ARRAY": "DLBA",
    "PLAIN": "PLAIN",
}


def rs_bytes(rs: str) -> int:
    return int(rs[:-1]) << {"K": 10, "M": 20}[rs[-1]]


def load_jsonl(name: str) -> list[dict]:
    return [json.loads(line) for line in (DATA / name).read_text().splitlines() if line.strip()]


writes = {(w["day"], w["name"]): w for w in load_jsonl("writes.jsonl")}
shortlist = json.loads((HERE / "shortlist.json").read_text())
Z_LEVEL = shortlist["Z"]["spec"]["level"]

latest: dict[tuple, dict] = {}
for r in load_jsonl("results.jsonl"):
    if not r["label"].endswith("-smoke"):
        latest[(r["label"], r["day"], r["fmt"], r["query"], r["reader"], r["round"])] = r
bad_rows = [r for r in latest.values() if r["error"] or r["timeout"]]
good_rows = [r for r in latest.values() if not (r["error"] or r["timeout"])]

# runs[(storage, day, rs)][(fmt, query, reader)] -> {round: row}
runs: dict[tuple, dict] = defaultdict(lambda: defaultdict(dict))
for r in good_rows:
    runs[(r["storage"], r["day"], r["rs"])][(r["fmt"], r["query"], r["reader"])][r["round"]] = r


def recordsizes(storage: str, day: str) -> list[str]:
    return sorted({rs for (s, d, rs) in runs if s == storage and d == day}, key=rs_bytes, reverse=True)


def med(rows: dict, field) -> float:
    return median(field(r) for r in rows.values())


def amp(r: dict) -> float:
    return r["disk"] / r["needed"]


def wall(r: dict) -> float:
    return r["wall"]


def readers_of(cell: dict, fmt: str, query: str) -> list[str]:
    return [rd for rd in READERS if (fmt, query, rd) in cell]


def best(cell: dict, fmt: str, query: str, rnd: int | None = None) -> tuple[str, float] | None:
    """Best reader and its wall: median over rounds, or round `rnd`'s wall when given."""
    cands = []
    for rd in readers_of(cell, fmt, query):
        rows = cell[(fmt, query, rd)]
        if rnd is None:
            cands.append((med(rows, wall), rd))
        elif rnd in rows:
            cands.append((rows[rnd]["wall"], rd))
    if not cands:
        return None
    w, rd = min(cands)
    return rd, w


def f2(x: float | None) -> str:
    return "—" if x is None else f"{x:.2f}"


def f3(x: float | None) -> str:
    return "—" if x is None else f"{x:.3f}"


def mb(x: float) -> str:
    return f"{x / 1e6:.1f}"


def spec_line(spec) -> str:
    if spec is None:
        return "current writer"
    s = {k: v for k, v in spec.items() if v is not None}
    enc = s.pop("encodings", None)
    parts = [f"{k}={v}" for k, v in s.items()]
    if isinstance(enc, dict):
        parts.append("enc{" + ",".join(f"{c}:{ENC_SHORT.get(e, e)}" for c, e in enc.items()) + "}")
    elif enc is not None:
        parts.append(f"enc={enc}")
    return " ".join(parts)


def table(header: list[str], rows: list[list[str]]) -> list[str]:
    return ["| " + " | ".join(header) + " |", "|" + "---|" * len(header), *("| " + " | ".join(r) + " |" for r in rows)]


def section_formats(day: str) -> list[str]:
    out = [f"### 1. Formats ({day})", ""]
    base_size = writes[(day, "base")]["size"]
    rows = []
    for (d, name), w in writes.items():
        if d != day:
            continue
        tag = " (shortlist)" if name in shortlist else " (D9a)" if name in FMTS[1:] else ""
        rows.append(
            [
                f"`{name}`{tag}",
                spec_line(w["spec"]),
                mb(w["size"]),
                f"{w['size'] / base_size:.3f}",
                f2(w["write_s"]),
                f3(w["decode"]),
            ]
        )
    out += table(["name", "spec", "MB", "× base", "write s", "decode s"], rows)
    out += ["", f"Shortlist knob decisions (`shortlist.json`, from 2026-10-26 writes). `Z` zstd level: {Z_LEVEL}.", ""]
    rows = []
    for fmt in (f for f in FMTS[1:] if f in shortlist):
        entry = shortlist[fmt]
        checks = [v for k, v in entry.items() if isinstance(v, dict) and "passed" in v]
        checks += list(entry.get("knobs", {}).values())
        for c in checks:
            rows.append(
                [
                    fmt,
                    f"`{c['variant']}` vs `{c['root']}`",
                    f"{c['size'] / c['root_size']:.3f}",
                    f"{c['decode'] / c['root_decode']:.3f}",
                    f"{c['write_s'] / c['root_write_s']:.3f}",
                    f"{c['size_ok']}/{c['decode_ok']}/{c['write_ok']}",
                    "pass" if c["passed"] else "fail",
                ]
            )
    out += table(["format", "variant vs root", "size ratio", "decode ratio", "write ratio", "size/decode/write ok", "result"], rows)
    out += ["", "Chosen specs:", ""]
    out += [f"- `{fmt}`: {spec_line((shortlist.get(fmt) or writes[(day, fmt)])['spec'])}" for fmt in FMTS[1:]]
    return [*out, ""]


def fq_pairs(cell: dict) -> list[tuple[str, str]]:
    return [(f, q) for f in FMTS for q in QUERIES if readers_of(cell, f, q)]


def section_walls(storage: str, day: str, rs: str) -> list[str]:
    cell = runs[(storage, day, rs)]
    rounds = sorted({k for rows in cell.values() for k in rows})
    readers = [rd for rd in READERS if any(k[2] == rd for k in cell)]
    out = [
        f"### 2. Walls: {storage}-{rs} ({day})",
        "",
        f"Median wall seconds over rounds {rounds}. `*` = the cell's max/min wall over rounds exceeds {NOISE_MARK}.",
        "",
    ]
    rows = []
    for f, q in fq_pairs(cell):
        cells = []
        for rd in readers:
            rr = cell.get((f, q, rd))
            if not rr:
                cells.append("—")
                continue
            walls = [r["wall"] for r in rr.values()]
            mark = "*" if max(walls) / min(walls) > NOISE_MARK else ""
            cells.append(f2(median(walls)) + mark)
        rows.append([f, q, *cells])
    out += table(["format", "query", *readers], rows)
    out += ["", "Best reader per (format, query): medians over rounds.", ""]
    rows = []
    for f, q in fq_pairs(cell):
        rd, w = best(cell, f, q)
        rr = cell[(f, q, rd)]
        rows.append(
            [
                f,
                q,
                rd,
                f2(w),
                f2(med(rr, lambda r: r["cpu"])),
                mb(med(rr, lambda r: r["disk"])),
                mb(med(rr, lambda r: r["needed"])),
                f3(med(rr, amp)),
                f"{med(rr, lambda r: r['rss_peak_kib'] - r['rss_base_kib']) / 1024:.0f}",
            ]
        )
    out += table(["format", "query", "best reader", "wall s", "CPU s", "disk MB", "needed MB", "amp", "peak RSS MB above base"], rows)
    out += [
        "",
        "Within-round: `best_k(f, r, q) / min_g best_k(g, r, q)` per round `k`, next to the same ratio of medians.",
        "",
    ]
    rows = []
    for f, q in fq_pairs(cell):
        ratios = []
        for k in rounds:
            mine = best(cell, f, q, k)
            others = [b[1] for g in FMTS if (b := best(cell, g, q, k))]
            ratios.append(f3(mine[1] / min(others)) if mine else "—")
        med_others = [b[1] for g in FMTS if (b := best(cell, g, q))]
        rows.append([f, q, *ratios, f3(best(cell, f, q)[1] / min(med_others))])
    out += table(["format", "query", *(f"round {k}" for k in rounds), "medians"], rows)
    return [*out, ""]


def section_amp(storage: str, day: str, rs: str) -> list[str]:
    cell = runs[(storage, day, rs)]
    readers = [rd for rd in READERS if any(k[2] == rd for k in cell)]
    gaps = [r["gap_bytes"] for rows in cell.values() for r in rows.values()]
    out = [
        f"### 2a. Read amplification: {storage}-{rs} ({day})",
        "",
        f"Median over rounds of disk ÷ needed. `†` = above {AMP_MARK}. "
        f"`gap_bytes`: min {mb(min(gaps))} MB, median {mb(median(gaps))} MB.",
        "",
    ]
    rows = []
    for f, q in fq_pairs(cell):
        cells = []
        for rd in readers:
            rr = cell.get((f, q, rd))
            if not rr:
                cells.append("—")
                continue
            a = med(rr, amp)
            cells.append(f3(a) + ("†" if a > AMP_MARK else ""))
        rows.append([f, q, *cells])
    out += table(["format", "query", *readers], rows)
    return [*out, ""]


def section_by_rs(storage: str, day: str) -> list[str]:
    rss = recordsizes(storage, day)
    out = [f"### 3. By recordsize: {storage} ({day})", "", "Cells: `best(f, r, q)`, median wall seconds of the best reader.", ""]
    rows = []
    pairs = [(f, q) for f in FMTS for q in QUERIES if any(readers_of(runs[(storage, day, rs)], f, q) for rs in rss)]
    for f, q in pairs:
        cells = []
        for rs in rss:
            b = best(runs[(storage, day, rs)], f, q)
            cells.append(f"{f2(b[1])} ({b[0]})" if b else "—")
        rows.append([f, q, *cells])
    out += table(["format", "query", *rss], rows)
    out += ["", "Allocation MB (`alloc` of the `raw` row, median over rounds):", ""]
    rows = []
    for f in FMTS:
        cells = []
        for rs in rss:
            rr = runs[(storage, day, rs)].get((f, "raw", "os.read"))
            cells.append(mb(med(rr, lambda r: r["alloc"])) if rr else "—")
        if any(c != "—" for c in cells):
            rows.append([f, mb(writes[(day, f)]["size"]), *cells])
    out += table(["format", "file MB", *rss], rows)
    return [*out, ""]


def step1_rs_star(bestf, fmts: list[str], rss: list[str], say) -> dict:
    rs_star = {}
    say("Step 1, `rs*(f)`:")
    for f in fmts:
        present = [r for r in rss if bestf(f, r, "full") is not None and bestf(f, r, "tickers10") is not None]
        min_full = min(bestf(f, r, "full") for r in present)
        min_t10 = min(bestf(f, r, "tickers10") for r in present)
        qual = []
        for r in present:
            rf = bestf(f, r, "full") / min_full
            rt = bestf(f, r, "tickers10") / min_t10
            ok = rf <= RS_BAND and rt <= RS_BAND
            if ok:
                qual.append(r)
            say(
                f"- `{f}` {r}: full {f2(bestf(f, r, 'full'))} s (÷ min {f3(rf)}), "
                f"tickers10 {f2(bestf(f, r, 'tickers10'))} s (÷ min {f3(rt)}) → {'qualifies' if ok else 'no'}"
            )
        if qual:
            rs_star[f] = "1M" if "1M" in qual else max(qual, key=rs_bytes)
            how = "1M among qualifiers" if rs_star[f] == "1M" else "largest qualifier"
        else:
            rs_star[f] = min(present, key=lambda r: bestf(f, r, "full"))
            how = "none qualifies: argmin full"
        say(f"- **`rs*({f})` = {rs_star[f]}** ({how})")
    return rs_star


def decide(bestf, fmts: list[str], rss: list[str], lines: list[str] | None, sizes: dict, write_s: dict, rs_star: dict | None = None):
    """D11 steps 1-3 (steps 2-3 only when `rs_star` is given). `bestf(f, r, q)` -> wall or None.
    Returns (rs_star, eligible, tied, chosen)."""

    def say(s: str) -> None:
        if lines is not None:
            lines.append(s)

    if rs_star is None:
        rs_star = step1_rs_star(bestf, fmts, rss, say)
        say("")
    minima = {q: min(bestf(g, rs_star[g], q) for g in fmts) for q in SLACKS}
    ratios = {f: {q: bestf(f, rs_star[f], q) / minima[q] for q in SLACKS} for f in fmts}
    write_ok = {f: write_s[f] is None or write_s[f] <= WRITE_MAX_S for f in fmts}
    passing = [f for f in fmts if write_ok[f] and all(ratios[f][q] <= SLACKS[q] for q in SLACKS)]
    floor = min((sizes[f] for f in passing), default=None)
    eligible = [f for f in passing if sizes[f] <= SIZE_SLACK * floor]
    t10 = {f: bestf(f, rs_star[f], "tickers10") for f in fmts}
    min_t10 = min((t10[f] for f in eligible), default=None)
    tied = [f for f in eligible if t10[f] <= TICKERS_TIE * min_t10]
    chosen = min(tied, key=sizes.__getitem__) if tied else None

    say("Steps 2-3 (speed minima over the formats listed; size floor over the formats passing speed; tickers10 minimum over eligible formats):")
    say(
        "- minima: " + ", ".join(f"{q} {f2(v)} s" for q, v in minima.items())
        + f"; size floor {'—' if floor is None else mb(floor) + ' MB'}; tickers10 {f2(min_t10)} s"
    )
    for f in fmts:
        ws = write_s[f]
        parts = [f"write {'n/a' if ws is None else f2(ws)} s ≤ {WRITE_MAX_S}: {write_ok[f]}"]
        parts += [f"{q} {f2(bestf(f, rs_star[f], q))} s ratio {f3(ratios[f][q])} ≤ {SLACKS[q]}" for q in SLACKS]
        size_ratio = f3(sizes[f] / floor) if floor else "—"
        parts.append(f"size {mb(sizes[f])} MB ÷ floor {size_ratio} ≤ {SIZE_SLACK}")
        parts.append(f"tickers10 {f2(t10[f])} s ÷ min {f3(t10[f] / min_t10) if min_t10 else '—'} ≤ {TICKERS_TIE}")
        status = "tied" if f in tied else "eligible" if f in eligible else "passes speed, too large" if f in passing else "fails speed"
        say(f"- `{f}` at {rs_star[f]}: " + "; ".join(parts) + f" → **{status}**")
    say("")
    say(
        "Tied: " + (", ".join(f"`{f}` {mb(sizes[f])} MB" for f in tied) or "none")
        + (f" → **chosen `{chosen}` at {rs_star[chosen]}**" if chosen else " → **no eligible format**")
    )
    return rs_star, eligible, tied, chosen


def readers_step(chosen: str, rs: str, lines: list[str]) -> None:
    cell = runs[("hdd", DECISION_DAY, rs)]
    lines.append(f"Step 4, readers for `{chosen}` at {rs} (median wall s):")
    fastest = {}
    for q in DECISION_QUERIES:
        rd, w = best(cell, chosen, q)
        fastest[q] = w
        lines.append(f"- {q}: fastest `{rd}` {f2(w)} s")
    all_round = []
    for rd in READERS:
        ratios = {}
        for q in DECISION_QUERIES:
            rr = cell.get((chosen, q, rd))
            if rr:
                ratios[q] = med(rr, wall) / fastest[q]
        if len(ratios) == len(DECISION_QUERIES):
            ok = all(v <= RS_BAND for v in ratios.values())
            lines.append(f"- `{rd}` ratios: " + ", ".join(f"{q} {f3(v)}" for q, v in ratios.items()) + f" → {'within' if ok else 'not within'} {RS_BAND}")
            if ok:
                all_round.append(rd)
    lines.append(f"- single reader within {RS_BAND}× on every query: " + (", ".join(f"`{r}`" for r in all_round) or "none"))


def section_decision() -> list[str]:
    rss = recordsizes("hdd", DECISION_DAY)
    head = "### 4. Decision (hdd, 2026-10-26)"
    if len(rss) < 2:
        return [head, "", f"Not computed: recordsizes measured: {', '.join(rss) or 'none'} (need at least two).", ""]
    measured = [f for f in FMTS if any(k[0] == f for r in rss for k in runs[("hdd", DECISION_DAY, r)])]
    notes = []
    if len(rss) < len(D10_RS["hdd"]):
        notes.append(f"recordsizes measured so far: {', '.join(rss)} (D10 lists {', '.join(D10_RS['hdd'])})")
    if unmeasured := [f for f in FMTS if f not in measured]:
        notes.append("not measured: " + ", ".join(f"`{f}`" for f in unmeasured))
    out = [head + (", provisional" if notes else ""), ""]
    if notes:
        out += ["**provisional: " + "; ".join(notes) + "**", ""]
    out += [
        f"Constants (Q1): `WRITE_MAX_S = {WRITE_MAX_S}`, `FULL_SLACK = {FULL_SLACK}`, "
        f"`COLS3_SLACK = {COLS3_SLACK}`, `SIZE_SLACK = {SIZE_SLACK}`, `TICKERS_TIE = {TICKERS_TIE}`; "
        f"recordsize band {RS_BAND}; tparquet eligible (Q3): {TPQ_ELIGIBLE}.",
        "",
    ]
    sizes = {f: writes[(DECISION_DAY, f)]["size"] for f in FMTS}
    write_s = {f: writes[(DECISION_DAY, f)]["write_s"] for f in FMTS}

    def bestf_med(f, r, q):
        b = best(runs[("hdd", DECISION_DAY, r)], f, q)
        return b and b[1]

    rs_star, _, _, chosen = decide(bestf_med, measured, rss, out, sizes, write_s)
    out.append("")
    if chosen:
        readers_step(chosen, rs_star[chosen], out)
    tpq = ", ".join(f"`{f}`" for f in FMTS if f in TPQ_FMTS)
    out += ["", f"Step 5, without tparquet ({tpq} excluded; `rs*` as in step 1):", ""]
    no_tpq = [f for f in measured if f not in TPQ_FMTS]
    _, _, _, chosen_nt = decide(bestf_med, no_tpq, rss, out, sizes, write_s, rs_star)
    out.append("")
    if chosen_nt:
        readers_step(chosen_nt, rs_star[chosen_nt], out)
    out.append("")
    if chosen and chosen_nt and chosen_nt != chosen:
        times = ", ".join(
            f"{q} {f3(bestf_med(chosen_nt, rs_star[chosen_nt], q) / bestf_med(chosen, rs_star[chosen], q))}"
            for q in COST_QUERIES
        )
        out.append(f"Cost of excluding tparquet (`{chosen_nt}` ÷ `{chosen}`): size {f3(sizes[chosen_nt] / sizes[chosen])}; best wall {times}.")
    else:
        out.append(f"Winner without tparquet is the same: `{chosen_nt}`.")
    out += ["", "Per-round evaluation (steps 1–3 with `best_k` in place of `best`):", ""]
    rounds = sorted({k for r in rss for rows in runs[("hdd", DECISION_DAY, r)].values() for k in rows})
    disagree = []
    for k in rounds:

        def bestf_k(f, r, q, k=k):
            b = best(runs[("hdd", DECISION_DAY, r)], f, q, k)
            return b and b[1]

        rs_k, eligible_k, tied_k, chosen_k = decide(bestf_k, measured, rss, None, sizes, write_s)
        pick = f"`{chosen_k}` at {rs_k[chosen_k]}" if chosen_k else "no eligible format"
        out.append(
            f"- round {k}: rs* " + ", ".join(f"`{f}` {r}" for f, r in rs_k.items())
            + f"; eligible {', '.join(f'`{f}`' for f in eligible_k) or 'none'}"
            + f"; tied {', '.join(f'`{f}`' for f in tied_k) or 'none'}; chosen {pick}"
        )
        if (chosen_k, chosen_k and rs_k[chosen_k]) != (chosen, chosen and rs_star[chosen]):
            disagree.append(f"round {k} picks {pick}")
    out += ["", "rounds agree with the medians: " + ("yes" if not disagree else "no: " + "; ".join(disagree))]
    return [*out, ""]


def main() -> None:
    out = ["# Format tuning bench summary", ""]
    out.append(f"Labels: {', '.join(sorted({r['label'] for r in good_rows}))} (`-smoke` labels excluded).")
    if bad_rows:
        out.append(f"Excluded {len(bad_rows)} error/timeout rows.")
    out.append("")
    for day in DAYS:
        out += [f"## {day}", ""]
        out += section_formats(day)
        for storage in STORAGES:
            for rs in recordsizes(storage, day):
                out += section_walls(storage, day, rs)
        for storage in STORAGES:
            for rs in recordsizes(storage, day):
                out += section_amp(storage, day, rs)
        for storage in STORAGES:
            if recordsizes(storage, day):
                out += section_by_rs(storage, day)
        if day == DECISION_DAY:
            out += section_decision()
    (DATA / "summary.md").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
