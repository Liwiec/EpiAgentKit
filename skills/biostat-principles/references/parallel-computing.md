# 并行计算与本机算力

本文件规定 R/Python 分析代码怎样充分利用本机多核与多线程，同时保证结果不随工作进程数改变。编写或修改会实际运行的分析、模拟、重采样、批量模型或信号处理代码时读取；单次快速计算、绘制单张图或只读问答不适用。

## 1. 判断是否并行

满足以下两项时默认并行，不等用户另行要求：

1. 计算可以拆成互不依赖的任务：bootstrap、置换检验、模拟重复、交叉验证折、多重插补的各次插补、按亚组/结局/暴露/参数批量拟合模型、逐文件或逐记录读入与预处理、超参数网格。
2. 串行总耗时预计超过约 30 秒，或单个任务耗时达到秒级。先用少量任务实测单任务耗时再估计，不凭感觉判断。

以下情况不另建进程池：

- 包本身已提供多线程参数，如 `data.table`、`ranger(num.threads)`、`xgboost(nthread)`、`lightgbm(num_threads)`、`glmnet` 的 `parallel`、scikit-learn 估计器的 `n_jobs`、polars 的默认线程池。优先把这些参数设为第 2 节的核数，不在外层再套一层并行。
- 任务过小，进程启动和数据传输开销大于计算本身；或步骤间有顺序依赖。
- 单进程峰值内存乘以工作进程数会超过可用内存约 70%。此时减少工作进程数，而不是放弃并行。

## 2. 核数与工作进程数

- 在 `02_code/00_setup.R|py`（轻量任务则在脚本顶部）集中定义一次 `N_WORKERS`，所有并行调用都引用它，不在各处写死数字或 `-1`。
- 默认值为“可用核数减 1，至少为 1”，给系统和交互操作留出一个核。允许环境变量 `EPI_N_WORKERS` 覆盖，便于在服务器、集群或与他人共用的机器上限流。
- 可用核数必须尊重容器、作业调度器和 CPU 亲和性限制：
  - R：`parallelly::availableCores(omit = 1)`；不用 `parallel::detectCores()`，它返回物理机全部核数，可能在共享机器上过量占用，也可能返回 `NA`。
  - R 环境没有 `parallelly` 且不能安装时（如断网沙盒），回退到 `parallel::detectCores() - 1`，并只在独占的机器或沙盒中使用。
  - Python 3.13 及以上：`os.process_cpu_count()`；更早版本在 Linux 用 `len(os.sched_getaffinity(0))`，其它平台回退到 `os.cpu_count()`。
- 内存敏感任务按“可用内存 × 0.7 ÷ 单任务峰值内存”估计上限，与核数取较小者。

```r
n_workers <- as.integer(Sys.getenv("EPI_N_WORKERS", NA))
N_WORKERS <- if (!is.na(n_workers)) {
  n_workers
} else if (requireNamespace("parallelly", quietly = TRUE)) {
  parallelly::availableCores(omit = 1)
} else {
  max(1L, parallel::detectCores() - 1L)
}
```

```python
import os

def available_cores() -> int:
    if hasattr(os, "process_cpu_count"):
        return os.process_cpu_count() or 1
    if hasattr(os, "sched_getaffinity"):
        return len(os.sched_getaffinity(0))
    return os.cpu_count() or 1

N_WORKERS = int(os.environ.get("EPI_N_WORKERS") or max(1, available_cores() - 1))
```

## 3. 避免线程超额占用

多进程并行时，每个工作进程内的 BLAS、OpenMP 和库内线程必须限制为 1，否则 `N_WORKERS × 每进程线程数` 远超核数，速度反而下降。只有外层不并行时，才把库内线程设为 `N_WORKERS`。

- R：在工作进程任务开头调用 `RhpcBLASctl::blas_set_num_threads(1)` 与 `RhpcBLASctl::omp_set_num_threads(1)`；使用 `data.table` 时同时 `data.table::setDTthreads(1)`。不为此安装 `RhpcBLASctl`：未安装时，在启动工作进程前设置环境变量 `OMP_NUM_THREADS=1`、`OPENBLAS_NUM_THREADS=1`、`MKL_NUM_THREADS=1`。
- Python：joblib 默认的 loky 后端会自动限制工作进程内线程；`concurrent.futures` 与 `multiprocessing` 不会，需在任务内用 `threadpoolctl.threadpool_limits(1)`，或在导入 numpy 之前设置上述环境变量。
- 不嵌套并行：外层已并行时，内层 scikit-learn `n_jobs`、`ranger(num.threads)` 等设为 1。

## 4. R 实现

- 默认使用 `future` 生态，与 tidyverse 主线一致：`purrr::map()` 换成 `furrr::future_map()`，`lapply()` 换成 `future.apply::future_lapply()`。用 `future::plan(future::multisession, workers = N_WORKERS)` 启动，用 `on.exit(future::plan(future::sequential), add = TRUE)` 或脚本结尾复原。
- `multisession` 在 Windows、macOS、Linux 都可用；`multicore` 与 `parallel::mclapply()` 依赖 fork，在 Windows 不可用、在 RStudio 中不稳定，只在确认运行于 Linux/macOS 终端时使用。
- 已有包内并行接口时直接使用，如 `boot::boot(..., parallel = "snow", ncpus = N_WORKERS)`（Windows 只能用 `"snow"`）、`mice::futuremice(..., n.core = N_WORKERS)`、tidymodels 调参在 `plan()` 设好后的并行执行；具体参数先按当前项目版本的帮助文档核对。
- 工作进程只传入任务需要的对象。大对象反复传输时先确认 `future.globals.maxSize`，必要时改为在工作进程内按路径读取，或把任务分块（`furrr_options(chunk_size = ...)`）。
- 长任务用 `progressr` 报告进度，不在工作进程中 `print()`。

## 5. Python 实现

- CPU 密集的纯 Python 或 numpy 任务：`joblib.Parallel(n_jobs=N_WORKERS)` 或 `concurrent.futures.ProcessPoolExecutor(max_workers=N_WORKERS)`。
- I/O 密集任务，如批量读取文件、下载已授权数据：`ThreadPoolExecutor`，线程数可高于核数。
- 并行入口必须放在 `if __name__ == "__main__":` 保护内。Windows 和 macOS 默认以 spawn 方式启动进程，缺少保护会反复执行脚本。任务函数定义在模块顶层，便于序列化。
- scikit-learn、lightgbm、xgboost 等优先使用自身 `n_jobs`/线程参数；polars 默认使用全部核，可用 `POLARS_MAX_THREADS` 限流。

## 6. 结果可复现

并行只改变运行速度，不得改变结果。

- 随机种子按任务分配，不按工作进程分配，这样结果不随 `N_WORKERS` 改变：
  - R：主进程 `set.seed()` 一次，`furrr_options(seed = TRUE)` 或 `future_lapply(..., future.seed = TRUE)` 为每个任务生成独立的 L'Ecuyer-CMRG 随机数流。不在工作进程内各自 `set.seed()`。`boot` 的 `"snow"` 并行与串行随机数流不同，需要与串行严格一致时改用 `future` 分配种子。
  - Python：`np.random.SeedSequence(seed).spawn(n_tasks)` 为每个任务生成子种子，任务内用 `np.random.default_rng(child)`；scikit-learn 估计器的 `random_state` 同样由任务子种子提供。
- 按任务编号收集与合并结果，不依赖完成先后顺序。
- 新写或改写并行代码后，用少量任务分别以 `N_WORKERS = 1` 和默认值运行一次，确认结果一致（随机任务逐值相同，浮点聚合在合理容差内）。这项检查用于发现种子分配和结果顺序错误；代码与输入未变时沿用上次结论，不在每次运行时重复。
- 总运行脚本把实际 `N_WORKERS`、并行后端和可用核数写入自动运行记录的环境信息。

## 7. 缺包与失败处理

`future`、`furrr`、`future.apply`、`parallelly`、`joblib`、`threadpoolctl` 属于普通分析包，缺失时按[运行环境与普通分析包](runtime-dependencies.md)装入项目隔离环境。安装失败或不允许安装时退回串行实现并说明原因，不改变统计方法。并行运行出现工作进程崩溃、内存不足或结果与串行不一致时，先减少 `N_WORKERS` 或改串行定位原因，不以捕获异常、跳过失败任务的方式继续。
