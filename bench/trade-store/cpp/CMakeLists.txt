# tpq_query: a thin CLI over arrow::dataset on the Arrow C++ fork (README.md). Configure with
# CMAKE_PREFIX_PATH=target/cpp/arrow-python/install; make -C cpp tpq-query does.
cmake_minimum_required(VERSION 3.25)
project(tpq_query LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

find_package(ArrowDataset REQUIRED)
find_package(Parquet REQUIRED)

add_executable(tpq_query tpq_query.cc)
target_compile_options(tpq_query PRIVATE -Wall -Wextra)
target_link_libraries(tpq_query PRIVATE ArrowDataset::arrow_dataset_shared
                                        Parquet::parquet_shared)
