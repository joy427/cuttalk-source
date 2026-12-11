# 短剪 CutTalk

把一段长视频剪成能独立讲清一件事的竖屏短片。短剪在电脑上找选段、跟随主体构图、排双语字幕，还能把关键数字、步骤和逻辑关系放进画面留白。

[下载 Windows 版](https://cuttalk.cn/download/) · [看成片演示](https://cuttalk.cn/#demo) · [提交问题](https://github.com/joy427/cuttalk-source/issues)

这里是 **v0.9.18 社区源码**，适合试运行、查看实现或一起改进剪辑体验。

## 从源码运行

需要 Windows 10/11 x64 和 Python 3.13。克隆后在仓库根目录打开 PowerShell。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B setup_yunet.py
.\.venv\Scripts\python.exe -B launch.py
```

浏览器会打开本机工作台 [127.0.0.1:8896](http://127.0.0.1:8896)。工作区默认在 `%LOCALAPPDATA%\CutTalk\Community\Workspace`，可用 `SHOTBENCH_DATA` 指定独立目录。`setup_yunet.py` 下载并校验人物检测模型。退出本地服务时运行 `.\.venv\Scripts\python.exe -B launch.py --stop`。

第一次可以载入自带样片，或者导入你有权使用的视频和同轴 UTF-8 SRT。已有 SRT 时可以立即试选段和导出。自动转录需要将 [SenseVoiceSmall INT8 模型](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models)的 `model.int8.onnx`、`tokens.txt` 放入 `models/sensevoice-small-int8/`。

导入你有权使用的公开 YouTube 视频还需要本机可以连接 YouTube。安装 [Node.js 22 或更新版本](https://nodejs.org/en/download)并加入 PATH，依赖表已包含 yt-dlp 及其配套 EJS 组件。如果视频需要登录或无法联网，可导入自己持有的视频文件。

多语种识别和离线翻译使用可选本地字幕模型及相应的运行库，可以通过 `CUTTALK_SUBTITLE_PACK` 指定已准备的组件目录。直接导入或手工校对中英 SRT 无需这些模型。

## 剪辑技术

| 能力 | 代码入口 |
| --- | --- |
| 根据转录推荐片段，回到原片核对起止时间 | [`clip_selection.py`](clip_selection.py) · [`clip_story.py`](clip_story.py) |
| 按原片顺序生成完整成片，保留章节、结论和待复核提醒 | [`clip_complete.py`](clip_complete.py) · [`chapter_topics.py`](chapter_topics.py) |
| 从真实画面标记整理无对白或实拍流程，用时间线复核成片 | [`clip_procedure.py`](clip_procedure.py) · [`editorial_review.py`](editorial_review.py) |
| 导入公开视频并显示下载阶段与进度 | [`youtube_download.py`](youtube_download.py) |
| 识别主体，决定竖屏构图和何时保留全景 | [`reframe.py`](reframe.py) · [`clip_composition.py`](clip_composition.py) |
| 校对两条字幕轨，保留原声导出 | [`subtitle_translation.py`](subtitle_translation.py) · [`clip_render.py`](clip_render.py) |
| 把数据、流程、时间线和关系图放进有空间的画幅区域 | [`video_explain.py`](video_explain.py) · [`explain_overlay.py`](explain_overlay.py) |
| 尝试关键帧对齐的无重编码剪切 | [`lossless_trim.py`](lossless_trim.py) |

选段、竖屏和图解可以在本机尝试，字幕可导入后手动校对。想让大模型辅助判断上下文和标题，可在工作台选择本机模型或自行配置服务。主动启用云端模型时，相关文本会提交给你选择的服务。

## 贡献

欢迎提交能复现的选段、构图、字幕或图解问题。请附系统版本、操作步骤和一段可公开的样片。提交日志前先移除密钥、工作区路径和私人素材。

源码采用 [MIT](LICENSE)。随仓库提供的样片及第三方组件见 [素材和许可](THIRD-PARTY.md)。
