# tparquet-core

The page payload of PCODEC, the Parquet compression codec of this repository (specified in
[`spec/FORMAT.md`](../../spec/FORMAT.md)): it compresses and decompresses one Parquet page
body, with no Parquet dependency. Decoding treats the payload as untrusted: no panics, and no
allocation the payload has not shown it needs.

Parquet files are read and written through the Arrow C++ fork in [`cpp/`](../../cpp), which
calls this crate through the C interface of [`rust/capi`](../capi).
