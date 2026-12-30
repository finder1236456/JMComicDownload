# JMComicDownload 2.1.0 构建与维护

## 构建候选包

下列环境只用于开发和测试。当前实测为 Windows 11 x64、Python 3.12.6 x64、Node.js 24.14.1、npm 11.11.0、Rust 1.101.0 的 x86_64-pc-windows-gnu 工具链、MinGW-w64 和系统 WebView2。请将 rustup、cargo、MinGW 的 bin 目录加入构建终端的 PATH。PySide6 仅供运行原 1.0 回归测试。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt -r tests/requirements.txt
.\.venv\Scripts\python.exe -m pip check
npm.cmd --prefix frontend ci
.\.venv\Scripts\python.exe -B packaging/windows/prepare.py
$env:RUSTFLAGS = "-C link-self-contained=yes"
$env:CARGO_TARGET_DIR = "$PWD\build\target"
.\.venv\Scripts\python.exe -B -m jmcomicdownload.build_windows
```

首次构建需要获取依赖。prepare.py 仅在本地缺少固定版本的官方 CPython 嵌入包和 WebView2 Evergreen Bootstrapper 时下载，并验证 SHA-256。可预先放入 build/v2tools，文件名与摘要见 [prepare.py](../packaging/windows/prepare.py)。更换引导程序时核对[微软分发指南](https://learn.microsoft.com/microsoft-edge/webview2/concepts/distribution)、数字签名、文件大小和摘要，同步更新 prepare.py、build.py、runtime.rs 和 tests/check_bundle.py 并完整重建。前端和 Rust 分别使用 package-lock.json 和 Cargo.lock。build.rs 从对应依赖提取 Windows GNU 构建使用的 WebView2Loader.dll。

默认产物是 `build/candidate/JMComicDownload.exe`，供验收。仅验收完成后才可用 `--bundle-only --deliver` 将同一构建的完整文件写入 dist，随后再次核对摘要。单独的 cargo build 产物没有运行环境。当前封装通过文件末尾的偏移和标志定位资源，签名工具会追加数据，签名前需先扩展尾部定位逻辑并重新测试。

## 运行机制

通信方法、字段及删除预览约定见 [桌面接口](IPC.md)。

- 原 PyInstaller onefile 需要在每次打开时展开 Python、Qt 和其他组件。2.0 由 Tauri 宿主直接打开本地 Vue 页面，后台线程并行准备独立 CPython。窗口不等待数据库或下载站点。图片、PDF、ZIP 写入器仅在需要时导入。
- 单文件顺序为宿主、内嵌 Python 压缩包、微软联网引导程序（1,997,576 字节）、尾部偏移。已有 WebView2 时直接打开窗口。缺失时宿主在单实例锁内校验引导程序，写出后再次核对摘要，使用 `/silent /install` 隐藏运行并等待安装结束。引导程序从微软联网获取运行时。重新探测成功后自动打开主窗口，失败时提示原因。诊断模式 `--benchmark` 和 `--self-test` 不执行安装。
- 根目录为 `%LOCALAPPDATA%\JMComicCenter`。运行库按 `runtime\win-x64\2.1.0\摘要.组名-序号` 隔离。core 只含基础解释器、标准库及应用，media 在第一次使用发现、下载、导出或重建封面时准备。每组在使用前验文件集合、长度和 SHA-256，发现修改则另建一组。缓存位置直接写新文件，避开跨盘改名。新生成的运行库校验完成后才可用。
- Rust 限定 IPC 方法和输出目录授权，前端无法传递可执行命令。后台通过标准管道收发带版本、请求编号、操作名和参数的单行 JSON，写操作带 requestId，数据库保留最近 1000 个回执。消息上限为 1 MiB。桌面不启动 HTTP 服务。
- center.lock 与旧版互斥。第二个实例通过当前配置目录对应的 Windows 事件唤醒主窗口。退出时先请求后台保存进度，再由 Job Object 兜底回收后台进程。

## 升级与回退

1. 完全退出旧版并保留下载目录。首次打开旧库会检查数据库，在同目录 backups 下通过 SQLite 在线备份生成 history-*.sqlite3，并核对完整性和任务数。迁移保留 tasks(id,data)，事务内追加索引及配置表。坏行留在 tasks 并标记在 issues_v2。
2. 上次仍在等待、下载或暂停中的记录转为已暂停，原状态存入 interrupted_v2。用户手动继续时才重新读取上游，复验断点。历史按 50 条分页查询，按需解析选中页。翻页采用 LIMIT/OFFSET，深页和含关键字搜索会增加数据库工作量。
3. 回到 1.0 前完全退出 2.0 并另存当前数据库、对应日志和下载目录。正常情况可直接用旧版读取两列任务表。只需恢复升级前快照时，先把现库和同名日志移至其他目录留存，再复制校验过的备份为 history.sqlite3。快照不含备份之后的记录，不会还原已删文件。旧版无法处理的损坏 JSON 应先在副本上修复。

## 验证

在仓库根目录执行，使用安装了 Edge 的测试机。运行时会自动打开测试窗口。请勿让多个脚本同时使用基准目录。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -B -m unittest -v jmcomicdownload.test_center tests.test_service tests.test_protocol tests.test_discovery
& $py -B tests/check_bundle.py
cargo test --release --locked --manifest-path src-tauri/Cargo.toml
& $py -B tests/browser.py
& $py -B tests/desktop.py
& $py -B tests/performance.py 1 1 firstProbe
& $py -B tests/performance.py 10 30 validation 60
$p = Start-Process -FilePath ".\build\candidate\JMComicDownload.exe" -ArgumentList "--self-test" -WindowStyle Hidden -Wait -PassThru
if ($p.ExitCode) { throw "Self-test failed" }
Get-Content -Encoding UTF8 "$env:LOCALAPPDATA\JMComicDownload-Benchmark\self-test.json"
& $py -B tests/performance.py 0 3 afterExport
& $py -B tests/lifecycle.py
& $py -B tests/migration.py
& $py -B tests/workload.py
& $py -B tests/summarize.py
```

desktop.py 使用独立临时目录和 Windows UI 自动化。performance.py 与 migration.py 只重建带 .test-profile 标记且无锁的 JMComicDownload-Benchmark。lifecycle.py 会故意损坏这个测试目录中的 app.zip，验证隔离修复。离线用例使用测试生成的图片和上游响应，结果见 [验收记录](VALIDATION.md)。
