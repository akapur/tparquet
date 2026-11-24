import io

import pyarrow as pa
import pyarrow.parquet as pq

COLS = {
    "i64": pa.array(range(1000), pa.int64()),
    "u8": pa.array([i % 7 for i in range(1000)], pa.uint8()),
    "ts": pa.array(range(1000), pa.timestamp("ns", tz="UTC")),
    "s": pa.array(["AAPL"] * 1000),
    "b": pa.array([True] * 1000),
}
ENCS = ["PLAIN", "DELTA_BINARY_PACKED", "BYTE_STREAM_SPLIT", "DELTA_BYTE_ARRAY", "DELTA_LENGTH_BYTE_ARRAY"]

for name, arr in COLS.items():
    for enc in ENCS:
        for use_dict in (False, True):
            try:
                pq.write_table(pa.table({name: arr}), io.BytesIO(), use_dictionary=use_dict, column_encoding={name: enc})
                result = "ok"
            except Exception as e:
                result = f"{type(e).__name__}: {str(e)[:70]}"
            print(name, enc, "dict" if use_dict else "nodict", result)
