# Nikon Z8 统一版交互测试台 (`z8-interactive-lab`)

[English](README.md) | **简体中文**

面向 **Nikon Z8（C3.11 / `V71.7-r25` 无 Fenestra `C 4.10` / `V71.7-r17` / 任意自定义 `main.main`）** 的本地刷机前旗舰级全系统仿真与手工交互测试台，基于**统一版 QEMU `11.1.1`**（原生 Apple Silicon 构建，融合上游 `WonderLantern/z8-qemu`、`WonderLantern/z63-qemu` 精选 EXPEED 7 外设与本地 Z8 独占增强）。

---

## 核心架构升级（三步融合一览）

### 第一步：统一 QEMU `11.1.1` 基座 + Z8 独占增强
- **升级至上游 `WonderLantern/z8-qemu`（commit `d50b07d`，QEMU `11.1.1`）**：
  - 完整 **Wave5 视频编解码**（`wave5-vpu-model` + `wave5-host-codec-diagnostic` + `wave5-host-decoder-diagnostic`，基于 Homebrew `ffmpeg 9.1` `libavcodec`）与本地 **16 对齐编码高度 / `YUVJ420P` 修复**（`wave5-coded-height-align`）；
  - 原生 **HE / HE\* 压缩管线**（`engine152c-stream-receiver-model`、`engine152c-he-still-model`）与 **CPU-RAM 45MP JPEG 注入**（`engine15e2-cpu-ram-source-model`）；
  - **48 kHz 立体声机身音频输出**（`serial5-audio-output` → `wav` / `coreaudio`，支持网页一键下载 `audio-out.wav`）+ **TX16 窄 16-bit 铃声/音效模型**（`serial5-tx16-ring-model`、`serial5-tx16-sfx-model`）；
  - 真实 **SDHCI 控制器**（`0x17820000`）、**3 核 DSP 启动与完整会话邮箱**（`dsp-boot-mailbox-model` + `dsp-session-init-model` + `dsp-motion-functional-model` + `dsp-correction-init-model`）；
  - **原生 STM32F4 EX MCU** + **`144×168` 肩屏 Top-LCD** 渲染（`toplcd-live`）+ QEMU 11 API-7 **`libz8trace.dylib`** 动态插桩插件；
  - 保留全部本地 Z8 独占增强：零停顿 **`scanout-live` v2**（`<IIIIIIIIQQQQ` 64 字节 seqlock 共享内存，含 LCD + Top-LCD + 眼控状态标志）、**眼控传感器**（GPIO44 `0x0d15100c` bit13 + GIC INTID 68 + I2C ch3 `0x38`，默认远离=背屏 LCD，支持实时切换 EVF）、**CFexpress 冷复位热插拔**（`cfexpress-card` / `cfexpress-card-present`）、`icount_set_warp_inhibit` 与 `nikon-z8-bringup` 机器别名（继承 `nikon-z8-full-lab` 全部能力）。

### 第二步：精选移植 `WonderLantern/z63-qemu` EXPEED 7 通用外设
经与本地 Z8 `C3.11` 固件逐地址交叉核对，EXPEED 7 硬件寄存器与中断完全一致：
- **STM32 时钟与 TIM10 节流（`0058`）**：支持 `Z8_MCU_SYSCLK_HZ` 环境变量覆盖与 TIM10 1 ms 捕获节流，避免原生 MCU 空转拖慢仿真速度。
- **机身 6 轴 IMU（ICM-42688-P，`0050`）**：挂载于 **I2C ch3 地址 `0x68`**（`WHO_AM_I = 0x47`），完整 8 Bank 寄存器、加速度/陀螺仪/2048 B 时间戳 FIFO，并与 Z8 方向寄存器 `0x1d` 联动；支持运行期 QMP / 网页实时切换 `imu-mg`（水平/竖拍/俯拍）与 `imu-dps`（定速摇拍 / `sine` 手持微抖）。
- **虚拟 Z 卡口镜头对端（`0057`）**：挂载于 **Serial ch3**（8 MHz 16-bit 帧协议 + GPIO RDY/REQ），上报合成变焦镜头 **`10-1000mm f/1`**，支持运行期装卸（`lens-mounted`）与实时变焦（`lens-focal-mm` `10..1000`）。
- **设备模式 USB-C DWC3 + USB/IP（`0046`）**：完整 DWC3 控制器（`0x17880000`，GIC SPI `108`）、USB PHY0（`0x17A20000`）、Type-C Assist（`0x17A40000`，GIC SPI `109`）、VBUS GPIO 与内建 **USB/IP 服务端**；配套纯 Python 跨平台 PTP 客户端 [`z8_ptp_client.py`](z8_ptp_client.py)（无需 Linux `vhci-hcd`，macOS 原生直连）。

### 第三步：动态真实 Bayer 传感器图源
- **动态 Bayer 共享内存热注入（`bayer-live` / `bayer-live-file`）**：
  - 彻底打破静态彩条限制！通过 `NZ8B` 64 字节 seqlock 共享内存实时喂入任意 12/14-bit 线性 RGGB 传感器画面，自动失效 `raw_pipeline_cache[0..2]` 并在不重启 QEMU 的情况下于 1 秒内刷新真实 Z8 实时取景画面（适合测 3D LUT、胶片模拟、HDF 高光晕影、自动测光与人像/鸟类画面）。
  - 配套 [`bayer_feed.py`](bayer_feed.py) 支持 5 种内置测试场景（`colorchecker` 24 色卡、`night_hdf` 夜景散景光斑、`portrait` 人像、`bird_sky` 蓝天飞鸟、`gradient` 色带渐变）以及**直接上传任意 PNG / JPG / WebP 照片实时转换为 12-bit RGGB 灌入传感器**。

---

## 一键启动与 Web 交互控制台

```bash
cd lab
./start_lab.sh
```

浏览器访问 **`http://127.0.0.1:8788/`**（默认自动加载统一版 QEMU `11.1.1`、中文界面，并自动拉起 `bayer.shm`、`usbip.sock` 与 48 kHz WAV 音频录制）。

右侧控制台提供 **4 个标签页**：
1. **实时诊断**：固件 Build ID、当前菜单页、NoFenestra 硬件门控、V71.7 Layer 0 / 3D LUT、实况照片与回放状态。
2. **外设 & 图源（新增）**：
   - **动态传感器图源**：一键热切换原生彩条 / 24 色 ColorChecker / 夜景光斑 HDF / 人像 / 蓝天飞鸟 / 色带渐变，或直接选择本地 PNG/JPG 图片直灌传感器。
   - **眼控 EVF & 虚拟 Z 镜头**：切换背屏 LCD ↔ 贴眼 EVF、装卸镜头、滑块或快捷按钮调整 `10–1000mm` 焦距。
   - **机身 6 轴 IMU**：一键切换水平静止 / 竖拍 90° / 俯拍 90° / 横向摇拍 / 手持微抖 (`sine`)。
   - **USB-C DWC3 / USBIP**：拔插 USB-C 数据线、查看 USB/IP PTP 连接命令与枚举状态。
3. **固件与虚拟卡**：热切固件、切换卡预设（`nofenestra` / `fenestra` / `blank` / `safeflag` / `none`）、导入 `.cube` LUT、浏览/下载虚拟卡内文件。
4. **事件与日志**：实时操作事件流与 QEMU `stderr` 尾部日志。

### 常用启动参数

```bash
# 1. 测试任意指定固件（原厂 C3.11 或改版 main.main）
./start_lab.sh --main /path/to/your/main.main

# 2. 测试空白卡 Safe Bypass (NO_CARD) 或 SAFE.FLAG 旁路
./start_lab.sh --card-mode blank
./start_lab.sh --card-mode safeflag

# 3. 测试带完整 Fenestra 插件的虚拟卡（STARTUP-Z8.0 + 5 个 .wlm）
./start_lab.sh --main /path/to/your/v71r7-lut-preview/main.main \
               --card-mode fenestra

# 4. 导入本地整个目录的 .cube LUT 到虚拟卡 FENESTRA/LUTS/
./start_lab.sh --lut-dir /path/to/my-luts

# 5. 复用同一张虚拟卡文件（跨进程测试冷重启持久化）
./start_lab.sh --card ./my-test-card.raw --reuse-card

# 6. 指定端口（多实例并行测试）
./start_lab.sh --port 8790
```

---

## 配套命令行工具

### 1. 动态传感器推图 (`bayer_feed.py`)
```bash
# 将内置场景或任意照片推送到正在运行的 bayer.shm
.venv/bin/python3 bayer_feed.py --shm runs/<session>/bayer.shm --scene colorchecker
.venv/bin/python3 bayer_feed.py --shm runs/<session>/bayer.shm --image /path/to/photo.jpg --width 640 --height 428

# 导出为标准 32 字节头 NZ9RAW1 文件（可直接传给 -M statistics-raw= 或 bayer-live-file）
.venv/bin/python3 bayer_feed.py --image /path/to/photo.jpg --write-raw /tmp/scene.raw
```

### 2. USB/IP PTP 客户端 (`z8_ptp_client.py`)
在网页「外设 & 图源」插入 USB-C 数据线并复制页面显示的 `usbip.sock` 路径后：
```bash
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock info
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock ls
python3 z8_ptp_client.py unix:/tmp/z8u-xxxxxx/usbip.sock get-latest ./out/
```

---

## 键盘快捷键

| 按键 | 功能 |
| :--- | :--- |
| `↑` `↓` `←` `→` 或 `W` `A` `S` `D` | 机身方向键 |
| `Enter` | `OK` 确认 |
| `M` | `MENU` 菜单 |
| `P` | `PLAY` 回放 |
| `I` | `i` 菜单 |
| `V` | `● REC`（回放实况照片 / 录像） |
| `H` | 切换半按快门（按下 / 释放） |
| `Space` | 快门拍照宏（Half → Full → Release + GPIO） |
| `R` | 释放快门 |

---

## 重新编译统一版 QEMU `11.1.1` 与三层自动化验证

### 增量 / 全量构建
```bash
python3 tools/build.py --jobs 8
```
- 产出二进制：`.build/build/qemu-system-aarch64`（增量重编仅需 ~5 秒）
- 产出插件：`.build/build/libz8trace.dylib`（macOS）或 `libz8trace.so`（Linux，QEMU 11 API-7）
- 清单文件：`.local/build-manifest.json`

### 运行三层综合验证套件
```bash
python3 tests/test_unified_11_qemu.py --qemu .build/build/qemu-system-aarch64
```

#### 已验证通过的测试回执（2026-12-04）
- **Tier 1（Host C11 ASan + UBSan 单元测试）**：`PASS` — ICM-426xx IMU 40 包 FIFO 与时间戳、Z 卡口镜头帧协议与 `85mm → code=98` 编码、动态 Bayer seqlock 零内存越界。
- **Tier 2（QEMU `11.1.1` 实时 QTest + QMP 硬件子系统回归，7/7 PASS）**：
  - USB DWC3 (`0x17880000`) + Type-C Assist (`0x17a40000`) + USB/IP Socket 监听；
  - I2C ch3 `0x68` ICM-42688-P (`WHO_AM_I = 0x47`) + 运行期 `imu-mg` / `imu-dps`；
  - 合成 Z 卡口镜头（`10-1000mm f/1`，运行期装卸与变焦 `135mm`）；
  - Dynamic Bayer (`NZ8B` shm + `NZ9RAW1` 文件热重载)；
  - 眼控 GPIO44 + I2C `0x38` 对端；
  - CFexpress 冷复位热插拔周期；
  - QEMU 11 API-7 `libz8trace` 插件加载。
- **Tier 3（真实 Nikon Z8 固件 `v71r7-nofenestra/final/main.main` 全系统启动 + 动态图源热切换）**：`PASS` — `25.05s` 完成引导出图（`1024×682`），运行期零重启热切换 `night_hdf`（实测背屏变化 `651,206` 像素）与 `colorchecker`（变化 `534,279` 像素），真实固件完成 7 次眼控 I2C `0x38` 写配置，`z8_unk = 0`、`z9_unk = 0`、`panics = 0`。
- **真实浏览器全链路 UI 验收（`http://127.0.0.1:8789/`）**：`PASS` — `0` JS 控制台报错、`0` HTTP 4xx/5xx 失败请求；实测 LiveView `15.6–16.4 fps` 零停顿推流、网页按钮热切 `colorchecker` / `night_hdf`（`SHM 热重载 = 2`）、镜头变焦 `85 mm (code=98)`、IMU `1000:0:0`、USB-C `VBUS=1` 与实机中文菜单全通。

---

## 仿真能力与实体真机边界

- **已在本地 QEMU `11.1.1` 闭环覆盖的**：菜单与中文字体/布局、按键与拨轮交互、3D LUT 与胶片模拟/HDF 实时取景着色（支持**任意真实照片或色卡直灌传感器**）、Safe Bypass（无卡 / `SAFE.FLAG`）、双卡持久化与冷重启恢复、息屏/唤醒（`ev=7/8/15`）、CFexpress 热插拔、48 kHz 立体声 WAV 音频导出、Wave5 HEVC/AVC 编解码（16 对齐修复）、HE/HE\* 压缩流、眼控 EVF/LCD GPIO44 + I2C 切换、机身 6 轴 IMU 姿态/抖动注入、虚拟 Z 镜头焦距与装卸、USB-C DWC3/USBIP PTP 联调、`libz8trace` 动态追踪，以及 `Z8_UNKNOWN` / `PANIC` / `err_hist` 零异常审计。
- **仍需实体真机最后复核的**：物理传感器高速连拍极限 DDR 带宽与噪声特性、真实 EXPEED 7 硬件协处理器逐周期耗时与热功耗、物理光学防抖/马达响应、实体 Wi-Fi/BLE 无线射频以及物理 `1280×960` EVF 面板光学显示观感。

---

## 开源归属与许可

本项目遵循 **`GPL-2.0-or-later`** 许可协议，基于并致谢上游开源贡献：
- [QEMU 11.1.1](https://www.qemu.org/)
- [WonderLantern/z8-qemu](https://github.com/WonderLantern/z8-qemu)（`d50b07d`，Copyright (C) 2026 RdWing / GoldJohnKing）
- [WonderLantern/z63-qemu](https://github.com/WonderLantern/z63-qemu)（`2587125`，补丁 `0046` / `0050` / `0057` / `0058`）
