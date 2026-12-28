# JMComicDownload 1.0.0

Windows x64 桌面下载工具。一次粘贴多个作品编号，选择保存位置，即可在本机排队下载、暂停续传和导出。支持原始图片、逐页 PNG 压缩包、PDF 和长图 PNG。

**[下载 JMComicDownload.exe](https://github.com/finder1236456/JMComicDownload/releases/download/v1.0.0/JMComicDownload.exe)**　·　[查看 v1.0.0 发布说明](https://github.com/finder1236456/JMComicDownload/releases/tag/v1.0.0)

本项目的下载功能依赖 **[hect0x7/JMComic-Crawler-Python](https://github.com/hect0x7/JMComic-Crawler-Python)**。1.0.0 使用 [jmcomic 2.7.17](https://github.com/hect0x7/JMComic-Crawler-Python/tree/v2.7.17) 获取作品信息、章节和页面。桌面界面、下载队列、历史记录和导出功能由 JMComicDownload 实现。

![JMComicDownload 1.0.0 桌面窗口，使用本地示例数据展示队列和导出选项](docs/preview.png)

## 开始使用

1. 下载发布页中的 **JMComicDownload.exe**，双击打开。程序已包含运行环境，无需安装 Python 或运行 BAT。单文件启动时需要几秒钟解包。
2. 在左侧粘贴作品编号、带 JM 前缀的编号或含 `/album/编号` 的链接。多条内容可用换行、空格、逗号或分号分隔。
3. 勾选一种或多种格式，点击 **浏览** 选择保存目录。默认使用系统下载文件夹下的 `JMComic`。
4. 点击 **加入下载队列** 或按 **Ctrl + Enter**。右侧显示页数、进度和导出状态。点击文件夹图标即可查看结果。

下载方式为 `local`，文件保存在本机。读取作品和下载页面需要联网。请仅下载有权保存的内容。

## 导出格式

| 选项 | 保存结果 | 适用场景 |
| --- | --- | --- |
| 原始图片 | 按章节和页码保存上游还原后的图片，保留源格式 | 保留 WebP、JPEG 或原始动图 |
| ZIP (PNG) | 解压后按章节排列，每页都是独立 PNG 文件 | 按页阅读或导入看图工具 |
| PDF | 每张图片一页，保持原始宽高比 | 连续翻页阅读 |
| 长图 PNG | 全部页面按顺序垂直拼接成一张 PNG，窄页居中补白 | 纵向滚动阅读 |

**ZIP (PNG) 和长图 PNG 的区别**是前者一页一张，后者整部一张。ZIP 中的 JPEG、WebP 等会实际转码为 PNG，已有 PNG 直接写入。转换可能增加文件体积。同步勾选原始图片时，原文件不受影响。

ZIP 中的非 PNG 动图、PDF 和长图使用动图首帧。超长图片可能超过部分看图软件的像素上限。

## 队列、续传和历史

- **批量下载**按加入顺序执行，同一批编号自动去重。同一保存目录已有未完成任务时，可从原记录继续或重试。已完成作品再次下载会新建带序号的文件夹。
- **暂停与继续**以整张图片为单位。暂停会等待当前操作结束。重新打开程序后点击继续，程序会重新读取章节信息，跳过校验通过的本地页面，补下缺失或损坏的图片。
- **失败重试**默认每次请求超时为 25 秒，失败最多自动重试两次。仍失败时可单独点击重试，也可在失败分类中全部重试。悬停在错误文字上可查看详情。
- **导出进度**在选择打包或合成格式时预留最后 20%。中断的导出会重新生成。未选原始图片时，缓存保存在作品目录的 `.pages` 下，成功导出后清理本次使用的缓存。
- **下载记录**可按编号、标题和状态筛选。移除记录会保留文件，但该记录无法再用于续传。

为兼容旧版桌面下载中心，历史数据库仍位于 `%LOCALAPPDATA%\JMComicCenter\history.sqlite3`。升级前请关闭旧版，保留原下载目录。历史和下载文件不随仓库分发。

## 依赖与开发

感谢 [hect0x7](https://github.com/hect0x7) 及上游贡献者。上游项目采用 MIT 许可，原文见 [jmcomic 许可声明](licenses/jmcomic-LICENSE.txt)。本项目独立维护，使用 PySide6 构建桌面窗口、Pillow 处理图片、ReportLab 生成 PDF。

[构建和离线测试](docs/BUILD.md) · [提交问题](https://github.com/finder1236456/JMComicDownload/issues)

反馈问题时请附版本、导出格式、操作步骤和错误信息，并隐藏私人路径、登录信息及下载记录。
