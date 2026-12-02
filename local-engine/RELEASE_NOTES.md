# Galaxy Local Engine 0.15.3

Windows 便携式本地 yt-dlp + FFmpeg 下载引擎。

## 安装方式

1. 下载 `GalaxyLocalEngine-Windows.zip`。
2. 可用 `SHA256SUMS.txt` 校验 ZIP 完整性。
3. 完整解压 ZIP，不要直接在压缩包内运行。
4. 双击 `install.cmd`。
5. 程序直接安装在当前解压文件夹，不复制到 AppData。
6. FFmpeg 与 `yt-dlp.exe` 已内置，首次安装无需访问 GitHub，也无需另外下载依赖。
7. 下载的视频、音频、图片与文档默认保存在解压目录下的 `downloads` 文件夹。
8. 返回 SparkDownloader，等待显示 **“本地引擎已连接”** 后即可使用。

## 0.15.3

- 原生桌面工作台 UI 1.8：导航、下载区和任务区重排，独立滚动与窄窗口布局，保留现有业务入口。
- 快速解析与预览绑定当前输入链接，修改链接时立即清除旧结果，避免异步返回覆盖及误提交旧任务。
- Windows 安装包新增可选 GalaxyNativeHost.exe 与 register-native-host.ps1，支持精确授权 Chrome、Edge、Firefox 扩展，主动解析公开作品、获取发布文案、选择画质和提交本机下载。
- Native Messaging 同时连接已启动的 Headless ASR 服务；模型需独立安装，逐字稿有容量上限。完整逐字稿仍可在本地引擎导出。无需扩大 HTTP 跨域权限，也不读取浏览器 Cookie。
- 安装、卸载及原生消息协议增加自动测试；Windows 正式发布流程只有通过成品测试后才上传安装 ZIP。
- 浏览器 FFmpeg/OCR 另由增强扩展提供；扩展不包含原生 yt-dlp，也不保证源站图片无水印。此版本不代表浏览器商店签名或全平台真实下载测试完成。

## 0.15.2

- 原生 Windows 工作台升级到 UI `1.7.0`：继续以 `GalaxyLocalEngine.exe` 自身的 Tk/Windows 界面作为正式入口，不使用 HTML Dashboard 替代 EXE UI。
- 按 UI Skills 的 `interface-design` / `frontend-design` / `better-ui` 原则重新收敛桌面层级：深石墨工作台、单一低饱和蓝色主操作色、更大的正文/标签/按钮文字、更明确的主工作区与下载队列分区。
- 修复 Windows 125% / 150% / 200% 显示缩放下文字和控件偏小的问题：不再强制 `tk scaling = 1.0`，改为尊重真实 Windows DPI。
- 快速下载区新增原生 **“网页原图 / 商品图集”** 操作，不依赖浏览器 Dashboard；商品页可直接在 EXE 内解析并提交原图下载。
- 为 Home Depot 商品图片增加专用公开 CDN 分辨率恢复：对 `images.thdstatic.com` 的 `_100/_145/_300/_400/_600/...` 派生图去重，并从高分辨率候选向下验证，避免命中 100×100 缩略图后立即停止。
- Home Depot 页面解析增加 `srcset`、`data-srcset`、zoom/high-res 等商品图库属性提取，同时保留动态 Edge/Chrome CDP 兜底。
- 对用户提供的 Internet #`700380885` / Model `hh-816` 增加真实公网回归：已验证 `_600.jpg` 对应资产可从公开 THD CDN 获取 **1000×1000** 实际像素版本；该商品公开 CDN 会把 `_1200/_1500/_2000/_2500/_3000/_4000` 请求统一限制为 1000×1000，因此不会把 URL 后缀误报成真实 4000px。
- 增加 Home Depot 实战 QA、Windows PyInstaller 成品 EXE UI Smoke、原生工作台截图、DPI/设计 Token/原图下载策略自测；不使用 TinyFish 或任何付费浏览器服务。

## 0.15.1

- 修正 V1.6 的界面层级：`GalaxyLocalEngine.exe` 本身重新作为正式 Windows 原生桌面程序，不再把 HTML Dashboard 当作默认启动界面。
- 原生 Tk 工作台重做为石墨灰界面 + 单一蓝色操作强调色，移除原先偏霓虹的紫色/青色视觉，并放大正文、标签、状态与按钮文字。
- 原生主窗口改为“下载工作区 + 运行侧栏”布局；快速下载仍通过既有 Desktop Hook 插入主工作区，不改变解析、队列、下载、恢复等业务逻辑。
- 按钮增加明确的 Hover / Press / Keyboard Focus 状态，保留 44px 最小交互目标。
- Windows EXE 图标重做为新的 `G + 下载箭头` 几何标识；正式 PyInstaller 构建通过 `--icon` 直接写入 `GalaxyLocalEngine.exe` PE 资源。
- 标题栏图标与 EXE 图标使用同一视觉语言，不再使用旧的轨道/紫青色图案。
- 版本修正为 Engine `0.15.1` / UI `1.6.1`，Windows UI Smoke 会同时验证源码 Tk 窗口和最终 PyInstaller 成品 EXE 可以正常构建与关闭。
- HTML / Headless Dashboard 保留为独立能力，但不再代表 `GalaxyLocalEngine.exe` 的默认用户界面。

## 0.15.0

- 新增活动媒体下载“暂停当前”：通过正常下载取消边界停止 worker，保留 yt-dlp `.part` / 分片文件，而不是挂起 Windows 进程。
- 普通 yt-dlp 任务使用明确的 `--continue` / `continuedl=True`，继续时从源站允许的最近检查点恢复。
- 新增重启恢复：程序退出、异常中断或电脑重启后，未完成的 `running / pausing` 任务会变为 `interrupted`，只进入可恢复任务列表，不会自动开始下载。
- 新增本机持久化恢复状态 `state/resume-jobs.json`；完整源 URL / Job payload 只保存在本机，Bridge 只向网页暴露脱敏后的任务摘要。
- Local Bridge 升级到 protocol v5，新增 `POST /pause`、`POST /resume` 与 `POST /resume/discard`；控制操作统一回到 Tk 主线程执行。
- 桌面任务中心新增“暂停 / 中断”筛选、暂停当前、继续 / 重新开始、放弃恢复；网页本机下载卡同步增加 Pause Current 和 Recoverable Jobs。
- 对不具备可靠字节级续传能力的来源明确标记 `restart`；当前微信视频号路径会显示“重新开始”，不会伪装成从原百分比精确续传。
- 修复暂停时临时 queue hold 的边界：继续、放弃恢复、暂停过程中取消都会恢复暂停前的队列状态；用户本来就暂停的队列仍保持暂停。
- 显式 Cancel 仍是终止操作，会清除该任务的恢复入口；关闭 Local Engine 时会先保存恢复状态并等待活动媒体 worker 安全退出。
- 新增永久 Pause/Resume 生命周期门禁，并把关键断言嵌入 Local Engine `--self-test`；正式 PyInstaller EXE、真实桌面 UI 构建、安装/协议生命周期继续作为发布阻断条件。
- 网站、Local Engine、官方下载路由和 GitHub 备用下载地址精确绑定 `local-engine-v0.15.0`。

## 0.14.1

- 修复 Windows 桌面端启动时 `expected integer but got "UI"` 的 Tk 字体解析崩溃。
- 新增源码与 PyInstaller `--windowed` 成品 EXE 的真实 UI 构建 Smoke；异常弹窗、启动死锁或 UI 构建异常会阻止发布。
- 正式 Release workflow 在上传 ZIP 前再次执行成品 EXE UI Smoke，不再只依赖 `--self-test`。
- 网站、下载路由和 GitHub 备份地址精确绑定 `local-engine-v0.14.1`。

## 0.14.0

- 新增统一任务中心：当前下载、等待队列、成功历史、失败历史与取消任务进入同一桌面工作区。
- 任务中心支持搜索、状态筛选、队列暂停、上移/下移、批量移到顶部和批量移除。
- 失败历史细分源站限流、Cookie、登录验证、磁盘、区域限制、内容不可用、FFmpeg、解析器、网络、403 与未知错误。
- 新增智能重试：网络、429 与未知瞬态失败可生成一次更保守的单任务恢复配置，不修改全局网络设置。
- 下载历史继续执行 URL/token/cookie/session/password/secret 等隐私脱敏。

## 早期版本摘要

- **0.13.0**：网络重试、分片/限速、磁盘健康、完成提醒与隐私安全诊断日志。
- **0.12.0**：历史搜索/重试、完整队列管理器、文件命名与来源目录设置。
- **0.11.0**：持久化下载历史、任务详情、等待任务上移/下移、完成后暂停/继续队列。
- **0.10.0**：深色桌面工作台、高级媒体预设、片段/章节、字幕/音轨、SponsorBlock、aria2c 与稳定版更新检查。
- **0.9.0**：稳定媒体优先解析、腾讯元宝浏览器登录复用、本地 yt-dlp + FFmpeg 主下载路径。
- **0.8.0**：有界 FIFO 媒体下载队列、可选 Download Archive、稳定 Bridge 错误码与精确版本下载资产。
- **0.7.0**：本地原图下载、超大图片本机直连、WebP/AVIF 转换与多图 ZIP。
- **0.6.0**：网页文档解析与 Edge/Chrome CDP 动态渲染兜底。

安装包内包含 `使用说明.txt` 和 `README.md`。如果以后移动整个解压文件夹，只需在新位置重新运行一次 `install.cmd` 以刷新 Windows 协议路径。

发布流程会在打包阶段校验 FFmpeg 与官方 `yt-dlp.exe` 的 SHA-256，并把已验证的可执行文件直接放入 ZIP。用户端安装过程不依赖 GitHub。