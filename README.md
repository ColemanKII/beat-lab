# Beat Lab

Windows 桌面音频工具。使用 BS-RoFormer 或 Mel-Band RoFormer 提取人声和伴奏，也可使用 Demucs 分成四轨。内置本地 NCM 转 MP3。

## 安装

1. 安装 64 位 Python 3.12，安装时启用 Windows 的 `py` 启动器和 Tcl/Tk。
2. 分离音轨需要支持 CUDA 的 NVIDIA 显卡及兼容 CUDA 12.8 的驱动。安装和首次加载各分离模型需要联网，CUDA 依赖和模型会占用数 GB 磁盘空间。
3. 双击 `Install.cmd`。安装完成后双击 `Start-Beat-Lab.cmd`。

## 使用

- **分离**：选择音频、输出目录和预设，点击「开始分离」。应用会在输出目录中新建子文件夹并写入 WAV。第一次使用预设时，音频分离库会获取所需模型。
- **转换**：点击「NCM 转 MP3」，把 NCM 文件拖到窗口里。MP3 保存到输入文件旁边，原文件保留，已有同名 MP3 会跳过。转换本身在本地完成，不需要显卡。
- **桌面入口**：可以为 `Start-Beat-Lab.cmd` 建立桌面快捷方式。

## 第三方组件

NCM 容器解析代码来自 [ncmdump-local v1.2.0](https://github.com/Calvin-Vollerei/ncmdump-local/tree/v1.2.0)，原有 [MIT 许可](work/ncm-converter/LICENSE) 和 [NOTICE](work/ncm-converter/NOTICE.md) 随附。PyTorch、audio-separator、TkinterDnD2、FFmpeg 和模型由各自上游分发并适用各自许可。项目不随附音乐、分轨文件、模型权重或预装的运行环境。
