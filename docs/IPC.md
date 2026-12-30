# 桌面接口与数据约定

桌面是一个 Tauri 主窗口和一个当前用户的独立 Python 工作进程。界面调用 [Pinia 数据层](../frontend/src/store.ts)，Rust 在 [主程序](../src-tauri/src/main.rs) 校验操作名，在 [进程桥接层](../src-tauri/src/bridge.rs) 分配编号并投递。Python 的请求循环是唯一的数据库写入方，下载线程仅投递事件。前端未获 shell 执行、任意文件读写或外部 URL 打开权限。

## 前端命令

| 命令 | 约定 |
| --- | --- |
| query | 参数为 method 和 params。下表列出可转发的方法，其他名称由宿主拒绝 |
| watch | 注册数值 Channel。收到变更序号后合并刷新，负值表示后台断开 |
| reconnect | 后台可用时复用现有进程，否则回收后重建 |
| choose_directory | 打开系统目录选择器，返回路径或 null |
| clipboard_text | 用户主动粘贴时读取文本，最长 10 万字符 |
| folder_open | 只收任务 key，从数据库查询已保存的绝对目录后打开 |
| check_release、open_project | 手动查询固定 GitHub Releases 接口，或打开预定义项目、上游、发布页 |
| clear_versions | 仅清理其他版本目录下符合缓存命名和文件检查的运行库组 |
| benchmark、mark | 识别诊断模式，仅在独立测试目录记录预定义时点 |

## 请求与响应

Python 从标准输入读取 UTF-8 JSON，每行一条，单条上限 1 MiB。标准输出只传协议，普通输出重定向到标准错误。id 用于匹配单次调用，requestId 用于写操作幂等。相同 requestId 对应不同内容会报错。超时时先刷新列表确认状态，不自动重发写操作。

```json
{"v":1,"id":7,"method":"tasks.list","params":{"view":"history","q":"","sort":"new","page":0,"limit":50}}
```

```json
{"v":1,"id":7,"data":{"items":[],"counts":{"all":0,"running":0},"total":0,"page":0,"issues":0,"speedBps":null,"revision":1}}
```

错误响应携带 id 和 error。事件携带 event 为 changed 及 revision。普通查询等待上限 30 秒，握手、删除预览和删除确认上限 180 秒，关闭请求上限 2 秒。hello、shutdown、media.init、selftest、cover.cached 和 folder.get 由宿主内部控制。前端不能加载指定 Python 模块或运行任意脚本。

| method | params 主字段 | 返回 |
| --- | --- | --- |
| tasks.list | view、q、sort、page、limit | 分页任务、分类计数、总数、页码、异常记录数、总速率和变更序号 |
| tasks.preview | text | 归一化、去重的编号数组 |
| tasks.add | requestId、text、path、formats | added 任务键、skipped 作品号和 errors |
| tasks.action | requestId、op、keys 或 view | ok 任务键和 processed 处理数量，op 为 pause、resume、retry |
| deletion.preview | keys、includeFiles | 返回 180 秒有效的单次 token 和记录。界面初始传 false，勾选本地文件后传 true。扫描后返回文件数 files、前 5 个相对路径 sample、是否按旧版规则匹配 legacy 和提示 warning。files 为 null 时不能删除文件 |
| deletion.files | token、key、offset | 从同一预览快照的指定偏移量读取最多 50 个相对路径，不接受客户端提供文件路径 |
| deletion.confirm | requestId、token、deleteFiles | 省略 deleteFiles 时保留本地文件。返回 ok 和 errors |
| cover.get | key | 本地 JPEG 的 data URL 或 null |
| discover.tags | 空对象 | 热门标签字符串数组 |
| discover.categories | 空对象 | 可排行的主分类，每项含 name、slug 和 subs。副分类含 name 和 slug |
| discover.list | mode 为 tag、category、rank 或 random。page 从 1 开始。标签传 tag，排行传 period（day、week、month、all），分类排行另传 category 和可选 sub 的 slug | items、total、pages。每项含 aid、title、author、category 和跨页序号 position。随机推荐只返回当前批次 |
| discover.cover | aid | 由 jmcomic 生成封面地址，返回内存中缩放的 JPEG data URL 或 null |
| preferences.get / set | 读取无需参数。写入含 requestId、path、formats、tasks、images、retries、timeout、tray、theme | 已保存的设置，含上次成功新建选择 last |
| cache.info / clear | 空对象 | 本地封面字节数或清理后的 0 |

## 任务与文件

发现查询和远程封面各最多并行 4 个请求，独立于数据库请求循环。只读结果按请求 id 匹配，界面忽略已切换筛选条件的旧响应。下载仍经过新建下载对话框和 tasks.add。

- key 是任务键，aid 是十进制作品号。formats 包含 images、zip、pdf、png 中的一项或多项。title、folder、created、detail、attempts 和旧版字段同名。新增 rev 标识单条索引版本。
- 状态从 queued 到 running，再进入 done、failed 或 pausing。暂停完成后进入 paused。继续与重试将可操作记录重新排队。启动恢复不会自动访问下载站点。
- 计量字段为 count、total、percent 和 speedBps。页数未知时显示待获取。速度取近 5 秒内成功图片响应的字节数除以观察时间，少于 0.5 秒或没有样本时返回 null。此指标不包含协议开销，不能等同于网卡速率。
- 单条与批量删除共用预览和确认。预览不会停止任务。新版任务使用登记的路径和摘要，旧版任务按作品目录、编号、格式、章节和页码规则匹配并在预览时生成摘要。删除前复核任务尝试次数、状态、目录、文件范围和摘要。范围变化、无法匹配或回收失败时保留对应记录。清单外文件和空目录不递归清理。
