# 构建 JMComicDownload 1.0.0

普通用户可以直接下载 [Windows x64 单文件程序](https://github.com/finder1236456/JMComicDownload/releases/tag/v1.0.0)。以下步骤面向维护者，已在 Windows 11 x64 和 Python 3.12.6 上验证。

## 创建环境

在仓库根目录打开 PowerShell。下载引擎来自 PyPI 的 `jmcomic==2.7.17`，无需克隆上游仓库。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\.venv\Scripts\python.exe -m pip check
```

## 测试和打包

```powershell
.\.venv\Scripts\python.exe -B -m unittest -v jmcomicdownload.test_center
.\.venv\Scripts\python.exe -B -m jmcomicdownload.build_windows
```

产物为 `dist\JMComicDownload.exe`。PyInstaller 使用 Windows 图形子系统，将图标、样式表、下载引擎、许可文件及运行库一起打包。构建脚本排除上游命令行入口。

## 验证发布文件

```powershell
$test = Start-Process -FilePath '.\dist\JMComicDownload.exe' -ArgumentList '--self-test' -PassThru -Wait
Get-Content -Encoding UTF8 "$env:TEMP\JMComicDownload-selftest.log"
if ($test.ExitCode -ne 0) { throw 'Self-test failed' }
Get-FileHash -Algorithm SHA256 '.\dist\JMComicDownload.exe'
```

离线测试使用临时数据库、程序生成的样例图片和模拟的网络响应。它覆盖批量队列、暂停、恢复、重试、历史、四种导出及窗口操作。ZIP 测试检查解压后 PNG 的文件头、尺寸、像素和透明度。源码测试另行验证程序入口。离线测试无法验证外部网站的可用性。

## 主要文件

| 文件 | 作用 |
| --- | --- |
| `jmcomicdownload/app.py` | 创建窗口、单实例锁与历史数据库 |
| `jmcomicdownload/ui.py` 和 `style.qss` | 桌面交互和界面样式 |
| `jmcomicdownload/engine.py` | 任务调度、上游调用、断点恢复与历史 |
| `jmcomicdownload/exports.py` | ZIP、PDF、长图和临时文件处理 |
| `jmcomicdownload/windows.py` | Windows 程序入口和离线自检 |
| `jmcomicdownload/build_windows.py` | 生成图标、版本信息和单文件 EXE |
