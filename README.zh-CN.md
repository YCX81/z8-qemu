# Nikon Z8 固件模拟器 (`z8-qemu`)

[English](README.md) | **简体中文**

> **文档导航**：[V71.7-r7 详细功能与仿真验证手册（简体中文）](docs/features-and-usage.zh-CN.md) · [Detailed Feature & V71.7-r7 Emulation Reference (EN)](docs/features-and-usage.md) · [配套机身端插件仓库 `fenestra-z8`](https://github.com/YCX81/fenestra-z8)

`z8-qemu` 是面向 **Nikon Z8** 的实验性硬件模拟器（机器名 `nikon-z8-lab` / `nikon-z8-full-lab` / `nikon-z8-bringup`），现已整体升级为统一版 **QEMU `11.1.1`** 旗舰基座，融合上游 [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu)（`d50b07d`）、精选移植的 [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) EXPEED 7 外设，以及仓库内置的 [`lab/`](lab/README.zh-CN.md) 实时交互实验台。

你可以在 **Linux、Windows WSL2 或 macOS（Apple Silicon / Intel）** 上直接启动提取出的 Z8 `MAIN` 固件，在浏览器里实时操作相机菜单与 15+ fps 实时取景、免重启热注入真实 Bayer 场景/照片、将 RAW（`.NEF`）/ HEVC·H.264 与 48 kHz 立体声音频写入虚拟 CFexpress 卡，并在不接触真机的前提下整机仿真验证配套仓库 [`fenestra-z8`](https://github.com/YCX81/fenestra-z8) 的两条固件演进线：
- **【最新 · 仓库全量升级至统一版 QEMU `11.1.1` + 内置 `lab/` 工作台】**：根目录 `qemu/`、`plugins/`、`tools/build.py`、`tests/`、CI 与内置 [`lab/`](lab/README.zh-CN.md) 已全线迁至 **QEMU `11.1.1`** 统一架构：
  - **上游 `WonderLantern/z8-qemu`（`d50b07d`）**：Wave5 H.264/HEVC 编解码、HE/HE\*、48 kHz 立体声音频输出、SDHCI 3.0（`0x17820000`）、3 核 DSP 引导与会话邮箱、`144×168` 肩屏、CFexpress 冷复位热插拔、QEMU 11 API-7 `libz8trace` TCG 插件；
  - **精选移植 `WonderLantern/z63-qemu` EXPEED 7 外设**：STM32 50 MHz 主频 / TIM10 节流、I2C ch3 `0x68` ICM-42688-P 6 轴机身 IMU、Serial ch3 合成 Z 卡口镜头（`10-1000mm f/1`）、DWC3（`0x17880000`）+ USB Assist（`0x17a40000`）设备模式 USB/IP 与纯 Python PTP 客户端（`lab/z8_ptp_client.py`）；
  - **动态真实 Bayer 热注入（`bayer-live`）**：支持 `NZ8B` 无锁共享内存与 `NZ9RAW1` 文件运行期免重启直灌色卡/人像/夜景光斑/任意 PNG·JPG；
  - **一键内置交互工作台（`lab/`）**：`cd lab && ./start_lab.sh` 直接拉起零停顿 LCD + 肩屏网页控制台与全外设动态调节面板（`z8_unk = 0`、`z9_unk = 0`、`panics = 0`）。
- **【最新 · 纯净 EL1 旗舰】`V71.7-r31` 无 Fenestra 纯净 EL1 版（`Z_8_0416.bin`，显示 `C 4.16`，内部 `04.16.p0`，Build ID `0xb99c5ff2`，MAIN `34ab1a4d`）与 `V71.7-r30`（`C 4.15`，`0x834b413a`，MAIN `e2ba197f`）**：`r31` 已在统一版 **QEMU `11.1.1` Lab 中 6/6 全链路跑通原生 S&Q E2E**（视频菜单第 45 项 → Page `0x551`、`g2` 第 94 项、`g1` 视频 `i` 菜单第 39 项、`C 4.16 Pure EL1 +USB` 诊断、视频取景 `Fn2` 按住+拨盘黄色 `[S&Q]` 胶囊与 `i` 菜单拨盘实时切档；`z8_unk = 0`, `z9_unk = 0`, `panics = 0`）；`r30` 已通过 5 套全系统 QEMU 回归 + Mac Lab 2/2 E2E（含三风格光学 HDF `>25 RMS` 像素差异验收）。`r30`/`r31` 待最终 Z8 签收前诚实标为 `physical_camera_verified = false`（直接构建于已真机验证的 `V71.7-r25` `C 4.10` 与 `V71.7-r29` `C 4.14` 基线之上）。
- **Fenestra 5 插件 SDK 版 `V71.7-r17`（`Z8-v71.7r17-LutPreview-9be010ef`，内部 `04.06.p0`，Bootguard `0x03492697`）**：完整验证原厂照片菜单第 47 项实时 3D LUT、连续 Model 2A 实况连拍、息屏/唤醒与物理电源拨杆恢复、胶片模拟与 HDF、纯净 7 行 `Fenestra` 及全部 5 款三语 `.wlm` 插件（`#19-r17` 14/14、`#20-r17` 17/17、`#21-r17` 41/41 PASS）。

> [!IMPORTANT]
> **仅供电脑端仿真研究——严禁将派生文件刷入真机**
> - 本项目完全在电脑本地运行，**不会**连接实体相机，更不会执行任何刷机操作。
> - 仓库**不包含**尼康固件、密钥、真机传感器数据、预编译 Fenestra 固件或提取资产（如 `ZF_GRAIN.BIN`），你需要自行从官方升级包 `Z_8_0311.bin` 提取 `MAIN`。
> - 槽位扩容、竖屏重排等脚本生成的派生 `MAIN` 只是给 QEMU 加载的内存镜像，**不是相机升级包，严禁写入实体相机**。

---

## 界面一览

### 核心硬件仿真与原厂菜单

| 浏览器交互控制台 (`127.0.0.1:8788`) | LCD 模拟实时取景画面 |
| :---: | :---: |
| ![浏览器交互控制台](docs/images/web-console.png) | ![LCD 模拟实时取景](docs/images/liveview-lcd.png) |
| **原厂照片拍摄菜单** | **C64 自定义优化校准槽位扩容** |
| ![照片拍摄菜单](docs/images/menu-photo.png) | ![C64 优化校准槽位](docs/images/c64-slot-list.png) |

### `V71.7-r17` 整机仿真验证（`#19-r17` 14/14、`#20-r17` 17/17 & `#21-r17` 41/41 PASS）

| 纯净 7 行 `Fenestra` 主菜单 | `插件管理`（全部 5 款内置 `.wlm` 插件） |
| :---: | :---: |
| ![Fenestra 主菜单](docs/images/v717-fenestra-home-zh.png) | ![插件管理 5 插件](docs/images/v717-plugin-manager-5wlm-zh.png) |
| **照片拍摄菜单第 47 项（`选择 LUT`）** | **原生 3D LUT 分类浏览（`FENESTRA/LUTS/`）** |
| ![照片拍摄菜单第 47 项](docs/images/v717-lut-photo-menu-zh.png) | ![3D LUT 分类列表](docs/images/v717-lut-categories-zh.png) |
| **分页浏览 `.cube` 文件列表** | **3D LUT 已载入状态显示** |
| ![3D LUT 文件列表](docs/images/v717-lut-list-zh.png) | ![3D LUT 已载入状态](docs/images/v717-lut-loaded-zh.png) |
| **实时取景 3D LUT 生效画面** | **`3D LUT 调色` 插件（`lut.wlm`）主菜单** |
| ![实时取景 3D LUT 生效](docs/images/v717-lut-liveview-active.png) | ![3D LUT 插件主菜单](docs/images/v717-lut-plugin-root-zh.png) |
| **`胶片模拟 / HDF`（`filmsim.wlm`）主菜单** | **`filmsim.wlm` 调试设置子页** |
| ![胶片模拟主菜单](docs/images/v717-filmsim-root-zh.png) | ![胶片模拟调试子页](docs/images/v717-filmsim-debug-zh.png) |
| **`实况照片`（`livephoto.wlm`）主菜单** | **双卡 `C64 滤镜槽` 插件（`slotcard.wlm`）** |
| ![实况照片主菜单](docs/images/v717-livephoto-root-zh.png) | ![C64 滤镜槽插件](docs/images/v71-slotcard-zh.png) |
| **`竖屏录像` 运行期开关插件（`portrait.wlm`）** | |
| ![竖屏录像插件](docs/images/v71-portrait-wlm-zh.png) | |

---

## 功能总览

| 功能模块 | 启动入口 | 目前能做什么 | 当前限制说明 |
| :--- | :--- | :--- | :--- |
| **内置交互实验台（QEMU 11.1.1）** | `cd lab && ./start_lab.sh`<br>`python lab/z8_lab.py` | 零停顿 `1024×682` LCD + `144×168` 肩屏网页控制台，支持动态 Bayer 换景与本地照片上传（`bayer-live`）、IMU/镜头/眼控 EVF/USB-C/CFexpress 热插拔与 48 kHz 音频试听。 | 需用户自备提取后的 Z8 `MAIN`；画质来自宿主 Bayer 注入而非物理 CMOS/ISP 硅片。 |
| **CLI 菜单与模拟取景** | `Start-Z8.ps1`（Windows）<br>`tools/z8_run.py`（Linux/WSL） | 启动原厂 C3.11 进入模拟取景；支持无界面自动菜单往返测试。 | 依赖宿主侧虚拟 MCU 与合成 Bayer 图像，并非还原真实 CMOS/ISP 硬件画质。 |
| **`V71.7-r17` 整机仿真与 5 插件验证** | 虚拟 exFAT 卡 + 整机 `MAIN`<br>（配套 [`fenestra-z8`](https://github.com/YCX81/fenestra-z8)） | 整机验证纯净 7 行 `Fenestra`、全部 5 款三语 `.wlm` 插件、照片菜单第 47 项流式 `.cube` LUT + Movie `0 B` 挂起 + 物理电源拨杆 OFF→ON 与 `ev=15` 唤醒（`#19-r17` 14/14、`#20-r17` 17/17 PASS）、3 并发重叠实况连拍与 `LIVE_BUSY` 图标（`#21-r17` 41/41 PASS）、`0-diff` `.NEF` 与 EVF Pool #6 内存边界。 | 仓库不分发集成固件、`ZF_GRAIN.BIN` 或密钥；QEMU 仅建模 `1024×682` LCD 面板；`V71.7-r17` 标记为 **`physical_camera_verified = false`**。 |
| **严格启动硬件探针** | `Test-Z8.ps1`<br>`tools/z8_bringup.py` | 检查固件冷启动进度，一旦访问未建模的硬件寄存器（未知 MMIO）立即停机报错。 | 可选开启的 bootstrap/bus/serial/NAND 参数仅作测试假设，不代表裸机已完整驱动。 |
| **单张拍照与 NEF 导出** | `tools/z8_capture_probe.py`<br>`tools/z8_export_nefs.py` | 在虚拟 exFAT 卡上拍摄导出全尺寸 `8280×5520` 14-bit `.NEF`（packed14 或手动开启 `F0` 无损压缩），并用 LibRaw 逐像素比对内存快照。 | 仅支持快门触发后单张拍摄，**RAW 预拍摄尚未完成**；不含尼康 `HE`/`HE*` 压缩微码。 |
| **C32 / C64 优化校准槽位** | `tools/z8_slots_acceptance.py` | 将照片与视频自定义优化校准槽位从 9 个扩充至 **32 或 64 个**（`C-1`–`C-64`），支持 `.NP3` 导入、菜单选择、虚拟 NAND 保存与冷重启恢复。 | 运行于派生 `MAIN` 镜像；默认 `Start-Z8.ps1` 不自动开启。 |
| **竖屏界面、EVF 与扩展实验** | `experiments/20261114/`<br>`experiments/20261111/` | 收录竖屏视频 OSD 与直方图对齐补丁、Wave5 视频编码与 Live 音频模型、CFexpress 热插拔测试台、以及原生 EXMCU 唤醒源码。 | 默认 `tools/build.py` **仅构建根目录 `qemu/` 模型，不会自动打入 `experiments/` 下的补丁**。 |

---

## `V71.7-r31` / `V71.7-r30`（无 Fenestra 纯净版）与 `V71.7-r17` 整机仿真验证要点（配套 `fenestra-z8`）

### 1. 最新 `V71.7-r31`（`C 4.16`）与 `V71.7-r30`（`C 4.15`）无 Fenestra 纯净 EL1 整机 QEMU + 统一版 QEMU `11.1.1` Lab E2E

- **`V71.7-r31`（`Z_8_0416.bin`，`0xb99c5ff2`，MAIN `34ab1a4d`）统一版 QEMU `11.1.1` 6 链路原生 S&Q E2E**：**`6/6 PASS`**（`z8_unk = 0`、`z9_unk = 0`、`panics = 0`）— 完整核验视频拍摄菜单第 45 项 → Page `0x551`（14 行）、`g2` 自定义控制第 94 项（A–D 组 `Fn2` 绑定）、`g1` 视频 `i` 菜单第 39 项（`0x810C` 磁贴）、`Z8 扩展设置` 诊断页（`C 4.16 Pure EL1 +USB`）、视频取景 `Fn2` 按住+拨盘黄色 `[S&Q]` 胶囊以及视频 `i` 菜单指令拨盘实时调档（配套 81.8 MB 静态硬审计 82 处 Stage 1 钩子、CEVA-XM6 `69/69`、Host ASan `118/118`、ARM64 Unicorn `44/44`）。
- **`V71.7-r30`（`Z_8_0415.bin`，`0x834b413a`，MAIN `e2ba197f`）5 套全系统 QEMU + Mac Lab 2/2 E2E**：**`5/5 + 2/2 PASS`**（`z8_unk = 0`、`z9_unk = 0`、`panics = 0`）— 核验 Suite 1 菜单/持久化/待机唤醒/安全旁路 `28/28`、Suite 2A/2B 实况照片（`12 Mbps` HEVC + `DCIM/100LIVE_` Apple UUID 校验）与冷启三风格 HDF/动态 Zf 颗粒、Suite 3 原生 EX MCU EVF `9/9`、Suite 4 损坏 `PAIRQ.BIN` 回退 `.BAK` 断电续传 `9/9`，以及 Mac Lab 2/2 E2E（含三风格 HDF 标准/黑柔/白柔 `>25 RMS` 实测像素差异与 Live → PLAY → REC 桥接）。
- **实体相机验收状态与离线构建器**：`V71.7-r31`（`C 4.16`）与 `V71.7-r30`（`C 4.15`）待最终真机签收前均明确标为 **`physical_camera_verified = false`**（直接构建于已真机验证的 `V71.7-r25` `C 4.10` 与 `V71.7-r29` `C 4.14` 基线之上）；配套离线构建器 `fenestra-z8/research/z8-live/nfp-builder/`（CLI + macOS App `Z8 Patch Builder`）现已同步升级支持 `live-filmsim-nofenestra`（`V71.7-r31`）、`live-filmsim`（`V71.7-r17`）及上游 NFP `v0.5.1`。

### 2. Fenestra 5 插件 SDK 版 `V71.7-r17` 整机仿真验证（`Z8-v71.7r17-LutPreview-9be010ef`，`0x03492697`）

在 Fenestra 5 插件路线的联合验收中，`z8-qemu` 整机引导基于 Z8 `C3.11`（内部标识 `04.06.p0`、Bootguard Build ID `0x03492697`）的 **`V71.7-r17`（`Z8-v71.7r17-LutPreview-9be010ef`）** 固件与 7 文件虚拟 exFAT 存储卡：

- **虚拟 exFAT 卡 7 个核心交付文件**：`STARTUP-Z8.0`（`64 B`）、`filmsim.wlm`（`32,540 B`）、`livephoto.wlm`（`15,860 B`）、`lut.wlm`（`15,624 B`）、`slotcard.wlm`（`56,552 B`）、`portrait.wlm`（`7,348 B`）、`ZF_GRAIN.BIN`（`27,588 B`，用户自备），外加可选 `FENESTRA/LUTS/<分类>/*.cube` 或 `FENESTRA/*.cube`。
- **`#19-r17`（14/14 PASS，`z8_unk = 0`，`panic = 0`）**：核验纯净 7 行 `Fenestra`、全部 5 款三语 `.wlm` 插件（0 缺字）及统一 `调试设置` 子页、双槽配置持久化。
- **`#20-r17`（17/17 PASS，`z8_unk = 0`，`panic = 0`）**：核验照片拍摄菜单第 47 项流式 `.cube` LUT、Layer 0 528 KiB 预烘焙 LUT、45.4MP JPEG 调色 + `0-diff` `.NEF`、视频模式 `pool_suspend`（`0 B`）、冷重启自动恢复，以及物理电源拨杆 OFF→ON 与 `ev=15` 唤醒。
- **`#21-r17`（41/41 PASS，`z8_unk = 0`，`panic = 0`）**：核验 24 MiB L1 环形缓冲上的 3 并发重叠连续实况连拍（Model 2A）、JPG 配对票据去重、EVF/LCD 顶栏 `◎LIVE` 图标挂载及 `LIVE_BUSY`（`0xc03→0xc07→0xc03`）状态转换。
- **配套离线构建器（NFP `v0.5.1` 兼容 CLI + macOS App）**：配套仓库 [`YCX81/fenestra-z8`](https://github.com/YCX81/fenestra-z8) 的 `research/z8-live/nfp-builder/` 与 [`v71.7-r17` Tag](https://github.com/YCX81/fenestra-z8/releases/tag/v71.7-r17) 提供兼容上游 NFP `v0.5.1` 的离线 **CLI 工具包**与 **Apple 芯片 macOS App**（`Z8 Patch Builder`），可直接基于原厂 `Z_8_0311.bin` 构建上游 15 种组合或完整 `V71.7-r17`（`live-filmsim` + 开源 `FENESTRA/`）并通过 `verify.py` 逐字节核验。
- **配套离线验证**：0-Q-Spill 1,549 函数 0 spill、Host ASan+UBSan 72/72 PASS 及 11/11 套 ARM64/Unicorn 套件全通过（含 `r17_fixes_arm` 36/36）。

> [!WARNING]
> **QEMU 仿真边界与实机验收状态（`V71.7-r17`：`physical_camera_verified = false`）**
> 1. `z8-qemu` 仅建模 **`1024×682` LCD** 扫描输出（无物理 `1280×960` EVF 面板），模拟取景使用合成或宿主注入 Bayer 图像且 Wave5 同步完成（`avg_wait = 0`）。
> 2. `V71.1–V71.7-r16` 实体 Nikon Z8 的实拍与 USB 取证驱动了 `r8`–`r17` 全部根修；**`V71.7-r17`（`9be010ef`）在最终真机实测签收前，明确标记为 `physical_camera_verified = false`**。

---

## 环境部署、编译与使用速览

```bash
# 1. 安装依赖（Ubuntu 24.04 / WSL2，工作目录请放在 Linux 原生 ext4）
sudo apt-get update && sudo apt-get install -y build-essential ccache ninja-build \
  patch pkg-config libglib2.0-dev libpixman-1-dev zlib1g-dev libfdt-dev libjpeg-dev \
  libx264-dev libx265-dev libavcodec-dev libavutil-dev exfatprogs python3-venv exiftool
# macOS (Homebrew):
# brew install ninja pkg-config glib pixman jpeg-turbo x264 x265 ffmpeg dtc

# 2. 编译统一版 QEMU 11.1.1、libz8trace 插件与合成 Bayer 输入
git clone --branch main https://github.com/YCX81/z8-qemu.git && cd z8-qemu
python3 -m venv "$HOME/.local/share/nikon-z8-qemu/venv"
source "$HOME/.local/share/nikon-z8-qemu/venv/bin/activate"
python -m pip install -r requirements.txt -r requirements-capture.txt -r requirements-c10.txt
python tools/build.py --jobs 4
python tools/make_cmos.py

# 3. 无固件单元、C11 ASan/UBSan 与 QEMU 11.1.1 实机外设验证
sh tests/run.sh
python tools/smoke_qemu.py .build/build/qemu-system-aarch64
python tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64 --output .local/u11-check

# 4. 启动内置交互式实验台（浏览器访问 http://127.0.0.1:8788/，详见 lab/README.zh-CN.md）
cd lab && ./start_lab.sh --main ../.local/firmware/z8-c311-main.bin --raw ../.local/input.raw
```

- 将自行从官方 `Z_8_0311.bin`（`99,051,117 B`）提取的 `81,807,709 B` 原厂 `MAIN` 放于 `.local/firmware/z8-c311-main.bin`。
- Windows 下可直接运行 `.\Start-Z8.ps1`（浏览器访问 `http://127.0.0.1:8788/`）或 `.\Test-Z8.ps1`；单张 `.NEF` 拍摄与 `F0` 无损审计、C32/C64 NAND 四阶段验收及 `experiments/` 补丁基线规则，请参阅 **[V71.7-r7 详细功能与仿真验证手册（简体中文）](docs/features-and-usage.zh-CN.md)**。
- 提交代码前请运行 `python -B tools/audit_publication.py` 核对发布清单，严禁提交原厂固件、密钥或 `ZF_GRAIN.BIN`。

---

## 延伸阅读与致谢

- **综合手册**：[V71.7-r7 详细功能与仿真验证手册（简体中文）](docs/features-and-usage.zh-CN.md) · [Detailed Feature & V71.7-r7 Emulation Reference (EN)](docs/features-and-usage.md)
- **专题技术文档**：[编译细节](docs/build.md) · [固件准备](docs/firmware.md) · [C32/C64 槽位设计](docs/z8-c32.md) · [RAW 拍摄诊断](docs/z8-capture-probe.md) · [逐照片与 F0 审计](docs/z8-photo-audit.md) · [发布边界说明](docs/publication.md)
- **上游与开源许可**：基于 [QEMU 11.1.1](https://www.qemu.org/)，融合 [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu)、精选移植自 [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu) 的 EXPEED 7 外设以及 [WonderLantern/z9-qemu](https://github.com/WonderLantern/z9-qemu) 基础架构；使用 [LibRaw](https://github.com/LibRaw/LibRaw)；采用 `GPL-2.0-or-later` 许可（[COPYING](COPYING)、[NOTICE.md](NOTICE.md)）。
