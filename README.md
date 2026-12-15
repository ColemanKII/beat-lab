# Beat Lab 3.0

Windows 桌面音频工具。使用 BS-RoFormer 或 Mel-Band RoFormer 提取人声和伴奏，也可使用 Demucs 分成四轨。内置本地 NCM 转 MP3。

## 安装

1. 安装 64 位 Python 3.12，安装时启用 Windows 的 `py` 启动器和 Tcl/Tk。
2. 分离音轨需要支持 CUDA 的 NVIDIA 显卡及兼容 CUDA 12.8 的驱动。安装和首次加载各分离模型需要联网，CUDA 依赖和模型会占用数 GB 磁盘空间。
3. 如果希望运行环境、模型和默认输出放在 D 盘，先将源码解压到 D 盘。双击 `Install.cmd`。安装完成后双击 `Start-Beat-Lab.cmd`。

## 3.0 更新与升级

启动后进入「分离记录」。按歌曲、歌手或音轨搜索，展开歌曲即可试听各条音轨。底部播放器可控制播放进度，按空格暂停或继续。要处理新歌曲，请点击侧栏「新建分离」。

从 2.0 升级时，先关闭应用，备份原目录。将新版解压后把项目文件合并到原目录，保留原有的 work 和 tracks 内容，再运行 Install.cmd 更新依赖。请勿删除原来的音轨文件，历史记录只保存索引。

## 使用

- **分离**：拖入 NCM、MP3、WAV 或 FLAC，也可以点击「选择文件」。选好预设后点「开始分离」。首次使用预设时会下载模型。
- **结果**：界面显示处理阶段，完成后可试听各音轨或打开结果文件夹。默认将 WAV 写到项目下的 `tracks`，应用会记住上次使用的输出路径和预设。
- **转换**：点击「NCM 转 MP3」，把 NCM 文件拖到窗口里。MP3 保存到输入文件旁边，原文件保留，已有同名 MP3 会跳过。转换本身在本地完成，不需要显卡。
- **桌面入口**：可以为 `Start-Beat-Lab.cmd` 建立桌面快捷方式。

## 第三方组件

NCM 容器解析代码来自 [ncmdump-local v1.2.0](https://github.com/Calvin-Vollerei/ncmdump-local/tree/v1.2.0)，原有 [MIT 许可](work/ncm-converter/LICENSE) 和 [NOTICE](work/ncm-converter/NOTICE.md) 随附。PyTorch、audio-separator、TkinterDnD2、FFmpeg 和模型由各自上游分发并适用各自许可。项目不随附音乐、分轨文件、模型权重或预装的运行环境。

## 项目创作者 / Credits

- **[ColemanKII](https://github.com/ColemanKII)** — 项目发起人、创意与需求提出（Project Creator & Concept Design）。
- **[OpenAI Codex](https://github.com/codex)** — AI 共同开发者，主要负责代码实现（AI Co-developer）。

本项目由 ColemanKII 提出创意与需求，主要由 OpenAI Codex 完成代码实现，并非项目发起人独立编写。
