// tpq_query: one query over one Parquet or Arrow IPC file through arrow::dataset, timed, as one
// JSON line on stdout. A thin CLI: the filter, projection, pre-buffering and decoding are
// Arrow's, the same C++ code path as pyarrow's pq.read_table(filters=...) and
// ds.dataset(...).to_table(...). See README.md for the interface.

#include <sys/resource.h>

#include <charconv>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <limits>
#include <memory>
#include <optional>
#include <sstream>
#include <string>
#include <string_view>
#include <vector>

#include <arrow/api.h>
#include <arrow/array/concatenate.h>
#include <arrow/compute/api.h>
#include <arrow/compute/expression.h>
#include <arrow/compute/initialize.h>
#include <arrow/dataset/api.h>
#include <arrow/dataset/file_ipc.h>
#include <arrow/dataset/file_parquet.h>
#include <arrow/dataset/plan.h>
#include <arrow/filesystem/localfs.h>
#include <arrow/io/caching.h>
#include <arrow/io/file.h>
#include <arrow/io/interfaces.h>
#include <arrow/util/thread_pool.h>
#include <parquet/properties.h>

namespace {

namespace ds = arrow::dataset;
namespace cp = arrow::compute;

constexpr int kUsage = 2;
constexpr int kArrowError = 1;

constexpr const char* kHelp =
    "usage: tpq_query --file F [--format parquet|ipc] [--columns c1,c2,...] [--ticker T]...\n"
    "                 [--pre-buffer on|off] [--hole-size-limit BYTES --range-size-limit BYTES]\n"
    "                 [--from-memory] [--threads N]\n"
    "                 [--compare-to ORACLE [--oracle-format ipc|parquet]]\n"
    "\n"
    "Scans F with arrow::dataset and prints one JSON line:\n"
    "  {\"rows\": R, \"wall_s\": W, \"cpu_s\": C, \"read_bytes\": B, \"cpu_threads\": N,\n"
    "   \"io_threads\": M}  (plus \"equal\": true with --compare-to)\n"
    "\n"
    "  --format            format of F (default parquet)\n"
    "  --columns           columns to read (default every column)\n"
    "  --ticker            ticker == T; repeated: is_in(ticker, [...]); absent: no filter\n"
    "  --pre-buffer        Parquet pre-buffering (default on, as pq.read_table)\n"
    "  --hole-size-limit, --range-size-limit\n"
    "                      arrow::io::CacheOptions of the pre-buffer, with lazy=false\n"
    "  --from-memory       read F into memory first (not timed), then scan the buffer\n"
    "  --threads           capacity of Arrow's CPU thread pool (default 64)\n"
    "  --compare-to        run the same query on ORACLE and compare with Table::Equals;\n"
    "                      on a mismatch print the first differing column and row, exit 1\n"
    "  --oracle-format     format of ORACLE (default ipc)\n"
    "\n"
    "Exit 0 on success, 1 on an Arrow error or a mismatch, 2 on a usage error.\n";

struct Options {
  std::string file;
  std::string format = "parquet";
  std::optional<std::vector<std::string>> columns;
  std::vector<std::string> tickers;
  bool pre_buffer = true;
  std::optional<int64_t> hole_size_limit;
  std::optional<int64_t> range_size_limit;
  bool from_memory = false;
  int threads = 64;
  std::optional<std::string> compare_to;
  std::string oracle_format = "ipc";
};

struct UsageError {
  std::string message;
};

int64_t ParseInt(std::string_view flag, std::string_view text, int64_t min,
                 int64_t max = std::numeric_limits<int64_t>::max()) {
  int64_t value = 0;
  auto [end, ec] = std::from_chars(text.data(), text.data() + text.size(), value);
  if (ec != std::errc() || end != text.data() + text.size() || value < min || value > max) {
    throw UsageError{std::string(flag) + ": not an integer in [" + std::to_string(min) + ", " +
                     std::to_string(max) + "]: " + std::string(text)};
  }
  return value;
}

std::string ParseFormat(std::string_view flag, std::string_view text) {
  if (text != "parquet" && text != "ipc") {
    throw UsageError{std::string(flag) + ": parquet or ipc, not " + std::string(text)};
  }
  return std::string(text);
}

std::vector<std::string> SplitColumns(std::string_view text) {
  std::vector<std::string> out;
  std::string item;
  std::istringstream in{std::string(text)};
  while (std::getline(in, item, ',')) {
    if (item.empty()) throw UsageError{"--columns: empty column name"};
    out.push_back(item);
  }
  if (out.empty()) throw UsageError{"--columns: no column"};
  return out;
}

// Throws UsageError; returns nullopt for --help.
std::optional<Options> ParseArgs(int argc, char** argv) {
  Options o;
  bool has_file = false;
  bool has_oracle_format = false;
  for (int i = 1; i < argc; ++i) {
    std::string_view flag = argv[i];
    if (flag == "--help" || flag == "-h") return std::nullopt;
    if (flag == "--from-memory") {
      o.from_memory = true;
      continue;
    }
    if (i + 1 >= argc) throw UsageError{std::string(flag) + ": missing value"};
    std::string_view value = argv[++i];
    if (flag == "--file") {
      o.file = std::string(value);
      has_file = true;
    } else if (flag == "--format") {
      o.format = ParseFormat(flag, value);
    } else if (flag == "--columns") {
      o.columns = SplitColumns(value);
    } else if (flag == "--ticker") {
      o.tickers.emplace_back(value);
    } else if (flag == "--pre-buffer") {
      if (value != "on" && value != "off") throw UsageError{"--pre-buffer: on or off"};
      o.pre_buffer = value == "on";
    } else if (flag == "--hole-size-limit") {
      o.hole_size_limit = ParseInt(flag, value, 0);
    } else if (flag == "--range-size-limit") {
      o.range_size_limit = ParseInt(flag, value, 1);
    } else if (flag == "--threads") {
      // SetCpuThreadPoolCapacity takes an int
      o.threads = static_cast<int>(ParseInt(flag, value, 1, std::numeric_limits<int>::max()));
    } else if (flag == "--compare-to") {
      o.compare_to = std::string(value);
    } else if (flag == "--oracle-format") {
      o.oracle_format = ParseFormat(flag, value);
      has_oracle_format = true;
    } else {
      throw UsageError{"unknown option: " + std::string(flag)};
    }
  }
  if (!has_file) throw UsageError{"--file is required"};
  if (o.hole_size_limit.has_value() != o.range_size_limit.has_value()) {
    throw UsageError{"--hole-size-limit and --range-size-limit go together"};
  }
  if (has_oracle_format && !o.compare_to) {
    throw UsageError{"--oracle-format needs --compare-to"};
  }
  return o;
}

// The query of the options as the dataset's format, fragment scan options and scanner.
arrow::Result<std::shared_ptr<ds::FileFormat>> MakeFormat(
    const std::string& format, const Options& o,
    std::shared_ptr<ds::FragmentScanOptions>* scan_options) {
  if (format == "ipc") {
    *scan_options = nullptr;
    return std::make_shared<ds::IpcFileFormat>();
  }
  auto parquet = std::make_shared<ds::ParquetFileFormat>();
  auto options = std::make_shared<ds::ParquetFragmentScanOptions>();
  options->arrow_reader_properties->set_pre_buffer(o.pre_buffer);
  if (o.hole_size_limit) {
    auto cache = arrow::io::CacheOptions::Defaults();
    cache.hole_size_limit = *o.hole_size_limit;
    cache.range_size_limit = *o.range_size_limit;
    cache.lazy = false;
    options->arrow_reader_properties->set_cache_options(cache);
  }
  parquet->default_fragment_scan_options = options;
  *scan_options = options;
  return parquet;
}

arrow::Result<cp::Expression> MakeFilter(const std::vector<std::string>& tickers) {
  if (tickers.size() == 1) {
    return cp::equal(cp::field_ref("ticker"), cp::literal(tickers[0]));
  }
  arrow::StringBuilder builder;
  ARROW_RETURN_NOT_OK(builder.AppendValues(tickers));
  ARROW_ASSIGN_OR_RAISE(auto value_set, builder.Finish());
  return cp::call("is_in", {cp::field_ref("ticker")},
                  cp::SetLookupOptions(arrow::Datum(value_set)));
}

// Builds the scanner over one file (or its bytes); scanning it is the query.
arrow::Result<std::shared_ptr<ds::Scanner>> MakeScanner(ds::FileSource source,
                                                        const std::string& format,
                                                        const Options& o) {
  std::shared_ptr<ds::FragmentScanOptions> scan_options;
  ARROW_ASSIGN_OR_RAISE(auto file_format, MakeFormat(format, o, &scan_options));
  ARROW_ASSIGN_OR_RAISE(auto fragment, file_format->MakeFragment(std::move(source)));
  ARROW_ASSIGN_OR_RAISE(auto schema, fragment->ReadPhysicalSchema());
  // a FileSystemDataset of one file, as pyarrow's ds.dataset(path) and pq.read_table(path)
  ARROW_ASSIGN_OR_RAISE(
      auto dataset,
      ds::FileSystemDataset::Make(schema, cp::literal(true), file_format,
                                  std::make_shared<arrow::fs::LocalFileSystem>(),
                                  {std::move(fragment)}));
  ARROW_ASSIGN_OR_RAISE(auto builder, dataset->NewScan());
  ARROW_RETURN_NOT_OK(builder->UseThreads(true));
  if (scan_options) ARROW_RETURN_NOT_OK(builder->FragmentScanOptions(scan_options));
  if (o.columns) ARROW_RETURN_NOT_OK(builder->Project(*o.columns));
  if (!o.tickers.empty()) {
    ARROW_ASSIGN_OR_RAISE(auto filter, MakeFilter(o.tickers));
    ARROW_RETURN_NOT_OK(builder->Filter(filter));
  }
  return builder->Finish();
}

ds::FileSource PathSource(const std::string& path) {
  return ds::FileSource(path, std::make_shared<arrow::fs::LocalFileSystem>());
}

// read_bytes of /proc/self/io: bytes this process caused to be fetched from storage. An error
// when it cannot be read, so that a missing counter never reads as a page-cache hit (0 bytes).
arrow::Result<int64_t> ReadBytes() {
  std::ifstream io("/proc/self/io");
  std::string key;
  int64_t value = 0;
  while (io >> key >> value) {
    if (key == "read_bytes:") return value;
  }
  return arrow::Status::IOError("cannot read read_bytes from /proc/self/io");
}

double CpuSeconds() {
  rusage usage{};
  getrusage(RUSAGE_SELF, &usage);
  auto seconds = [](const timeval& t) { return t.tv_sec + t.tv_usec / 1e6; };
  return seconds(usage.ru_utime) + seconds(usage.ru_stime);
}

std::string ValueAt(const arrow::Array& array, int64_t row) {
  auto scalar = array.GetScalar(row);
  return scalar.ok() ? (*scalar)->ToString() : scalar.status().ToString();
}

// Prints the first differing column and row of two unequal tables to stderr.
arrow::Status ReportMismatch(const arrow::Table& got, const arrow::Table& oracle) {
  if (!got.schema()->Equals(*oracle.schema(), /*check_metadata=*/false)) {
    std::cerr << "mismatch: schemas differ\n  file:   " << got.schema()->ToString()
              << "\n  oracle: " << oracle.schema()->ToString() << "\n";
    return arrow::Status::OK();
  }
  if (got.num_rows() != oracle.num_rows()) {
    std::cerr << "mismatch: " << got.num_rows() << " rows, oracle " << oracle.num_rows()
              << "\n";
    return arrow::Status::OK();
  }
  for (int c = 0; c < got.num_columns(); ++c) {
    const auto& a = got.column(c);
    const auto& b = oracle.column(c);
    if (a->Equals(b)) continue;
    ARROW_ASSIGN_OR_RAISE(auto left, arrow::Concatenate(a->chunks()));
    ARROW_ASSIGN_OR_RAISE(auto right, arrow::Concatenate(b->chunks()));
    for (int64_t row = 0; row < left->length(); ++row) {
      if (!left->RangeEquals(row, row + 1, row, right)) {
        std::cerr << "mismatch: column " << got.schema()->field(c)->name() << ", row " << row
                  << ": " << ValueAt(*left, row) << ", oracle " << ValueAt(*right, row)
                  << "\n";
        return arrow::Status::OK();
      }
    }
  }
  std::cerr << "mismatch: Table::Equals is false, but no column differs\n";
  return arrow::Status::OK();
}

arrow::Result<int> Run(const Options& o) {
  ARROW_RETURN_NOT_OK(cp::Initialize());
  ds::internal::Initialize();
  ARROW_RETURN_NOT_OK(arrow::SetCpuThreadPoolCapacity(o.threads));

  ds::FileSource source = PathSource(o.file);
  if (o.from_memory) {
    ARROW_ASSIGN_OR_RAISE(auto file, arrow::io::ReadableFile::Open(o.file));
    ARROW_ASSIGN_OR_RAISE(auto size, file->GetSize());
    ARROW_ASSIGN_OR_RAISE(auto buffer, file->Read(size));
    ARROW_RETURN_NOT_OK(file->Close());
    source = ds::FileSource(std::move(buffer));
  }

  ARROW_ASSIGN_OR_RAISE(int64_t read_before, ReadBytes());
  double cpu_before = CpuSeconds();
  auto wall_before = std::chrono::steady_clock::now();
  ARROW_ASSIGN_OR_RAISE(auto scanner, MakeScanner(std::move(source), o.format, o));
  ARROW_ASSIGN_OR_RAISE(auto table, scanner->ToTable());
  std::chrono::duration<double> wall = std::chrono::steady_clock::now() - wall_before;
  double cpu = CpuSeconds() - cpu_before;
  ARROW_ASSIGN_OR_RAISE(int64_t read_after, ReadBytes());
  int64_t read_bytes = read_after - read_before;

  std::optional<bool> equal;
  if (o.compare_to) {
    ARROW_ASSIGN_OR_RAISE(auto oracle_scanner,
                          MakeScanner(PathSource(*o.compare_to), o.oracle_format, o));
    ARROW_ASSIGN_OR_RAISE(auto oracle, oracle_scanner->ToTable());
    equal = table->Equals(*oracle);
    if (!*equal) {
      ARROW_RETURN_NOT_OK(ReportMismatch(*table, *oracle));
      return kArrowError;
    }
  }

  std::printf(
      "{\"rows\": %lld, \"wall_s\": %.6f, \"cpu_s\": %.6f, \"read_bytes\": %lld, "
      "\"cpu_threads\": %d, \"io_threads\": %d%s}\n",
      static_cast<long long>(table->num_rows()), wall.count(), cpu,
      static_cast<long long>(read_bytes), arrow::GetCpuThreadPoolCapacity(),
      arrow::io::GetIOThreadPoolCapacity(), equal ? ", \"equal\": true" : "");
  return 0;
}

}  // namespace

int main(int argc, char** argv) {
  std::optional<Options> options;
  try {
    options = ParseArgs(argc, argv);
  } catch (const UsageError& e) {
    std::cerr << "tpq_query: " << e.message << "\n" << kHelp;
    return kUsage;
  }
  if (!options) {
    std::cout << kHelp;
    return 0;
  }
  auto result = Run(*options);
  if (!result.ok()) {
    std::cerr << "tpq_query: " << result.status().ToString() << "\n";
    return kArrowError;
  }
  return *result;
}
