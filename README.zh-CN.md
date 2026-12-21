# Nikon Z8 硬件模拟器 (`z8-qemu`)

[English](README.md) | **简体中文** · [交互式实验台 (`lab/`)](lab/README.zh-CN.md) · [编译细节](docs/build.md) · [固件准备](docs/firmware.md)

`z8-qemu` 是面向 **Nikon Z8** 的实验性 QEMU 硬件模拟器（机器名 `nikon-z8-lab` / `nikon-z8-full-lab` / `nikon-z8-bringup`），基于统一版 **QEMU `11.1.1`** 架构，融合上游 [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu)（`d50b07d`）、精选移植的 [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) EXPEED 7 外设以及内置 [`lab/`](lab/README.zh-CN.md) 实时交互实验台。

你可以在 **Linux、Windows WSL2 或 macOS（Apple Silicon / Intel）** 上启动任意自备的 Z8 `C 3.11` `MAIN` 镜像：
- **统一版 QEMU `11.1.1` 硬件引擎（`qemu/`、`plugins/`）**：
  - **上游 `WonderLantern/z8-qemu` + 本地 Z8 修复**：Wave521C H.264/HEVC 编解码（含 `INT_WAVE5_BSBUF_FULL` + `W5_UPDATE_BS` `R_BS0↔R_BS1` 码流环切与 16 对齐编码高度）、HE/HE\* RAW、48 kHz 立体声音频输出、SDHCI 3.0（`0x17820000`，`z8-sd-empty-fixture`）、3 核 DSP 引导与会话邮箱、`144×168` 肩屏、CFexpress 冷复位热插拔、眼控 EVF/LCD 切换与 QEMU 11 API-7 `libz8trace` TCG 插件；
  - **移植自 `WonderLantern/z63-qemu` 的 EXPEED 7 外设**：STM32 50 MHz 主频 / TIM10 节流、I2C ch3 `0x68` ICM-42688-P 6 轴机身 IMU、Serial ch3 合成 `"10-1000mm f/1"` Z 卡口镜头、DWC3（`0x17880000`）+ USB Assist（`0x17a40000`）设备模式 USB/IP 与纯 Python PTP 客户端（`lab/z8_ptp_client.py`）；
  - **动态真实 Bayer 热注入（`bayer-live`）**：`NZ8B` 无锁共享内存与 `NZ9RAW1` 文件运行期免重启直灌色卡/人像/夜景光斑/任意 PNG·JPG；
  - **一键内置交互工作台（`lab/`）与缓冲传输层（`tools/`）**：`cd lab && ./start_lab.sh --main <MAIN路径>` 拉起零停顿 `1024×682` LCD + `144×168` 肩屏网页控制台，支持通用 `--card-dir` 虚拟卡注入、全外设动态调节与缓冲 QMP/QTest/GDB 通信（`z8_unk = 0`、`z9_unk = 0`、`panics = 0`）。

> [!IMPORTANT]
> **仅供电脑端仿真研究——不含专有固件，严禁将派生镜像刷入真机**
> - 本项目完全在电脑本地运行，**不会**连接实体相机，更不会执行任何刷机操作。
> - 仓库**不包含**尼康原厂固件、密钥、传感器数据或第三方固件二进制，需自行准备本地提取的 Z8 `C 3.11` `MAIN`（`81,807,709 B`）。
> - `tools/build.py` 仅构建根目录统一版 QEMU `11.1.1` 模拟器模型（`qemu/` + `plugins/`）；早期原型快照仅保留于 Git 历史。

---

## 界面一览

| 浏览器交互控制台 (`127.0.0.1:8788`) | LCD 模拟实时取景画面 (`1024×682`) |
| :---: | :---: |
| ![浏览器交互控制台](docs/images/web-console.png) | ![LCD 模拟实时取景](docs/images/liveview-lcd.png) |
| **原厂照片拍摄菜单** | **单张 14-bit RAW 拍摄导出** |
| ![照片拍摄菜单](docs/images/menu-photo.png) | ![RAW 拍摄](docs/images/raw-recording.png) |

---

## 功能总览

| 组件 | 入口 | 能力说明 |
| :--- | :--- | :--- |
| **统一版 QEMU `11.1.1` 构建器** | `python3 tools/build.py --jobs 4` | 拉取固定版本 QEMU `11.1.1`，应用根目录 Z8 与 EXPEED 7 外设覆盖层，支持 `--extra-cflags`，编译 `qemu-system-aarch64` 与 `libz8trace`。 |
| **内置交互实验台（`lab/`）** | `cd lab && ./start_lab.sh --main <MAIN>` | 零停顿 `1024×682` LCD + `144×168` 肩屏网页控制台，支持动态 Bayer 换景与本地照片上传、IMU/镜头/眼控 EVF/USB-C/CFexpress 热插拔与 48 kHz 音频试听，支持通用 `--card-dir` 虚拟卡内容注入。 |
| **CLI 菜单与模拟取景** | `Start-Z8.ps1`（Windows）<br>`tools/z8_run.py`（Linux/WSL） | 启动原厂 Z8 `C 3.11` 进入模拟取景或无界面自动菜单往返测试。 |
| **严格启动硬件探针** | `Test-Z8.ps1` / `tools/z8_bringup.py` | 固件冷启动硬件探针，访问未建模 MMIO 寄存器立即停机报错。 |
| **单张拍照与 14-bit `.NEF` 导出** | `tools/z8_capture_probe.py` / `tools/z8_export_nefs.py` | 在虚拟 exFAT 卡上拍摄导出全尺寸 `8280×5520` 14-bit `.NEF`（packed14 或 `F0` 无损）并用 LibRaw 逐像素比对。 |
| **TCG 执行跟踪插件（`plugins/`）** | `plugins/build.py` / `plugins/z8trace.c` | 只读 QEMU 11 API-7 TCG 插件，支持调用点、内存监视与应用环形日志观测（`plugin-trace.log`）。 |

---

## 编译、验证与启动

```bash
# 1. 安装依赖（Ubuntu 24.04 / WSL2）
sudo apt-get update && sudo apt-get install -y build-essential ccache ninja-build \
  patch pkg-config libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev libjpeg-dev \
  libx264-dev libx265-dev libavcodec-dev libavutil-dev exfatprogs python3-venv exiftool
# macOS (Homebrew):
# brew install ninja pkg-config glib pixman jpeg-turbo x264 x265 ffmpeg dtc

# 2. 编译统一版 QEMU 11.1.1、libz8trace 插件与合成 Bayer 输入
git clone --branch main https://github.com/YCX81/z8-qemu.git && cd z8-qemu
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements.txt -r requirements-capture.txt
python tools/build.py --jobs 4
python tools/make_cmos.py

# 3. 开源清单审计、无固件单元测试与 C11 ASan/UBSan 验证
python -B tools/audit_publication.py
sh tests/run.sh
python tools/smoke_qemu.py .build/build/qemu-system-aarch64
python tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64 --output .local/u11-check

# 4. 启动内置交互式实验台（浏览器访问 http://127.0.0.1:8788/）
cd lab && ./start_lab.sh \
  --main ../.local/firmware/z8-c311-main.bin \
  --raw ../.local/input.raw
```

## 文档与开源许可

- [交互式实验台说明 (中文)](lab/README.zh-CN.md) · [Interactive Lab Guide (EN)](lab/README.md) · [TCG 跟踪插件 (`plugins/`)](plugins/README.md)
- [编译细节](docs/build.md) · [固件准备](docs/firmware.md) · [架构设计](docs/architecture.md) · [测试指南](docs/testing.md) · [发布边界说明](docs/publication.md)
- 基于 [QEMU 11.1.1](https://www.qemu.org/)、[WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu)、精选移植自 [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) 的 EXPEED 7 外设以及 [WonderLantern/z9-qemu](https://github.com/WonderLantern/z9-qemu)，采用 `GPL-2.0-or-later` 许可（[COPYING](COPYING)、[NOTICE.md](NOTICE.md)）。
