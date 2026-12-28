# 小米平板 6S Pro 12.4 · iPadOS 27 双系统

[English](README.md)

本分支从 [R4D](https://github.com/Acckion/UniXNU-sheng/tree/96584e8d403d0952df95b3ccd8458d8578d1796a) 分出，构建 [R4N 无线扫描候选](docs/tablet-network.md#r4n-scan-completion)。编译时使用原始 Data 种子，对照测试同时检查两份菜单中的卷标识。当前实机安装的是 [R4](docs/r3-handoff.md#r4-data-binding)，日志标记 `dual-r4`，本分支使用 `dual-r4n`。R3 系列旧镜像使用了错误的卷标识，请勿安装。

驱动返回扫描失败、取消或超时时，R4N 会结束当前等待，保留上次成功的记录，允许下一次符合条件的请求重新扫描。快速关闭再打开无线网络时，先处理上一轮取消通知，最长等 22 秒。模拟测试覆盖两种 iPadOS 27 配置。实机还需确认真实扫描、加入网络、熄屏唤醒后重连及访问网页。

[对照构建](docs/r1-build.md#package-decode-and-verify)沿用 R4D 的全部 68 个运行文件。核验脚本会解开两份完整菜单，比对图形插件、无线服务、信任缓存、根卷策略和数据种子。请保存每轮镜像的摘要和核验报告，单看 R4N 标记无法区分是否复用了运行包。

本分支 `ipados27-wifi-scan` 适用于已有独立 `darwin` 分区的 1 TB 版 sheng。无背景菜单等待 5 秒后默认进入 HyperOS，也可选 iPadOS 27.0.1（24A446）。[R3 启动记录](docs/r3-handoff.md)说明了 16 KiB 页内核的加载地址修复。实机已到达 I/O 初始化前的检查点，B 槽写入和完整读回一致。首次完整单次启动仍未识别到 iPadOS 的 USB 接口，桌面和永久菜单启动待实测。

- [小米 13 功能对照](docs/fuxi-port.md)及[逐文件清单](docs/fuxi-files.tsv)记录了复用、平板替代、关闭和缺失的项目。
- [双系统构建](docs/r1-build.md)和[菜单核验](docs/dual-menu.md)需要本机原始备份。公开仓库不附带系统镜像、设备身份或账户材料。
- [GPU](docs/tablet-gpu.md)、[纹理与壁纸](docs/tablet-graphics.md)、[触控与亮度](docs/tablet-input.md)、[无线网络](docs/tablet-network.md)和[启动自检](docs/tablet-selfcheck.md)各有主机检查说明。
- [Apple 账户、App Store、iCloud 和推送](docs/apple-services.md)保留系统原生认证和授权，尚未验证登录、下载、同步或实际投递。

**本分支只使用上面的双系统构建流程。** 下方保留上游 macOS 说明供对照。不要对该双系统布局执行下方单系统安装或格式化操作，也不要向 Android 的 userdata 写入 iPadOS。

## 上游 macOS 资料

属于 [UniXNU](https://github.com/UniXNU/UniXNU)。小米平板 6S Pro 12.4 (`sheng`, SM8550)，基于 [UniXNU-sm8550-common](https://github.com/UniXNU/UniXNU-sm8550-common)。

主力目标：**macOS 27.3 (`26C5035r`)** (16K CPU / 4K GPU 混合页，`NativeMetal`)。
iPadOS (`27` / `26` / `17`) 近期未维护，仍需测试。

## 硬件与特性状态 (macOS 27.3)

| 项目 | 状态 | 关键特性 |
| --- | --- | --- |
| CPU | ✅ 可用 | SM8550 8 核，16K/4K 混合页，Edge，DVFS，DDR BCM，温控 |
| GPU | ✅ 可用 | Adreno 740 (`NativeMetal`)，DCVS，LLCC |
| 内屏显示 | ✅ 可用 | 120 Hz 双 DSI，DPU 9.0 UBWC 4.0 直出，硬件 VSync，背光 |
| 外接显示器 | ✅ 可用 | USB-C DP Alt-Mode，DPU 9.0 UBWC 4.0，硬件 VSync，热插拔 |
| 视频硬解 | ✅ 可用 | `QcomIris` + VideoToolbox 硬解 (H.264 / HEVC / VP9 / AV1) |
| 存储 | ✅ 可用 | 原生 UFS 根分区，持久化 APFS Data |
| 触控 | ✅ 可用 | Novatek SPI 触控，防误触，唤醒恢复 |
| 键盘与输入 | ✅ 可用 | 磁吸 Pogo 键盘套，触控板，背光，霍尔合盖，外接 USB/蓝牙键鼠 |
| USB-C 与 OTG | ✅ 可用 | DWC3 Device + xHCI Host/OTG (硬盘/扩展坞)，UCSI，PS5169 |
| Wi-Fi 与网络 | ✅ 可用 | WCN7850 2.4/5 GHz，AWDL，USB 有线网卡 |
| AirDrop | ✅ 可用 | 仅所有人 |
| 蓝牙 | ✅ 可用 | WCN7850 HCI，音频与 HID |
| 音频与麦克风 | ✅ 可用 | 8 扬声器 Dolby/CS35L43 HAL，4 麦 SoundWire |
| 电池与充电 | ✅ 可用 | 双电量计，PD/MiPPS，官方温控与旁路，Pogo 协同 |
| 休眠与唤醒 | ✅ 可用 | 息屏待机，合盖/电源键休眠唤醒，核级 PSCI 休眠 |
| 光线传感器 | ✅ 可用 | QMI/SNS ALS 自动亮度 |
| 指纹 | ✅ 可用 | FPC1020 TA，`Xiaomi Fingerprint.app`，`sudo` PAM (自备 TA) |
| 按键与指示灯 | ✅ 可用 | 电源/音量键，状态 LED |
| 摄像头 | ✅ 可用 | Virtual UVC 1.1 (物理 `QcomCamera` 需 `cam=1`) |
| Apple 服务 | ✅ 可用 | Apple ID / iCloud，App Store，AirPlay，Apple Music |

## 构建、CI 与刷入教程

### 1. Fork 并选择 Release

Fork [UniXNU/UniXNU-sheng](https://github.com/UniXNU/UniXNU-sheng)。**必须**从 **`v1.0.1`** Release Tag 运行 CI（`main` 分支仍在开发中，暂不能刷入）。

> **`v1.0.1+` 说明**：[configs/companion-pins.toml](configs/companion-pins.toml) 已自动固定 `UniXNU`、`NativeMetal` 与 `uefi-sheng` 提交，`unixnu_ref` 和 `nativemetal_ref` 留空即可。（旧版 `v1.0.0` 需手动填入 `unixnu_ref=24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`。）

### 2. 账号、Seed 与 Data 大小

- **用户名 / 密码**：默认管理员 `unixnu` (自动登录、跳过 OOBE)。在仓库 Secret 添加 `UNIXNU_LAB_PASSWORD` (未设置则默认 `password`，首次登录后请修改)。本地构建可用 `make-macos-data-seed.py --user NAME:PASSWORD`。
- **Seed (可选)**：输入 `unique_chip_id` 或 Secret `UNIXNU_UNIQUE_CHIP_ID` (8 位十六进制，默认 `00000001`)。首次初始化 Data (`aks-data-identity=2`) 会为每台设备生成独立 AKS 身份，日常启动/升级默认 `aks-data-identity=1` 以保留现有钥匙串与 Apple ID 登录；自定义 Seed 同时分配独立 Wi-Fi/蓝牙 MAC。
- **Data 大小 (`data_size_gib`)**：默认 `210` GiB (iPadOS 27 为 `215` GiB)。双系统或分区小于 210 GiB 时按需填写 (仅 `init_data=true` 时生效)。

### 3. 可选专有文件 (Apple Music)

- **Apple Music FairPlay (可选)**：默认通过 `MusicBridge` (EME) 播放。如需原生 FairPlay，从 `arm64-v8a` Android 版 Apple Music APK 提取 `libCoreFP.so`、`libFPDIFor3P.so`、`libCoreADI.so`、`libCoreLSKD.so`、`libstoreapi.so` 到平板 `/private/var/db/unixnu-corefp/lib/` 并重载 `org.unixnu.corefp-helper`。

### 4. 下载 Apple 官方固件并构建根镜像 (首次安装)

1. 下载官方 `UniversalMac_27.3_26C5035r_Restore.ipsw` (链接见 `UniXNU/profiles/os/macos-27.3-26C5035r/profile.toml`)。
2. 按 [双系统分区指南](https://unixnu.com/porting/dual-system-partition) 分区 (或独占 `userdata`)。
3. 将 `UniXNU` 检出到 `configs/companion-pins.toml` 中固定的提交（旧版 `v1.0.0` 为 `24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`），并生成 `userdata-root.img`：

```sh
./unixnu build userdata -D ../UniXNU-sheng --os macos-27 --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw --dry-run
./unixnu build userdata -D ../UniXNU-sheng --os macos-27 --ipsw /path/to/UniversalMac_27.3_26C5035r_Restore.ipsw
```

### 5. 运行 CI

在 Fork 中进入 **Actions -> `package` -> Run workflow**，选择 **`v1.0.1`** Tag（不要选仍在开发中、暂不能刷入的 `main`），`unixnu_ref` 和 `nativemetal_ref` 留空即可（由 `configs/companion-pins.toml` 自动固定；旧版 `v1.0.0` 需填 `unixnu_ref=24d4779e28a6536f18d42bdcb1ea5ce8f5a09009`），设置 `os=macos`、`page_size=16k`、`ram` (`8gb`/`12gb`/`16gb`/`all`)、`init_data=true` 及 `data_size_gib` (按需)。下载 `images-macos-16k-*` (建议备份 `installation-seed-macos-16k`)。

### 6. 刷入 (按内存 SKU 匹配 Boot)

```sh
# 首次安装：刷入根镜像
fastboot flash userdata out/sheng/macos-27.3-26C5035r/sheng_macos/userdata/userdata-root.img
fastboot reboot bootloader

# 按内存选择 boot-8gb.img / boot-12gb.img / boot-16gb.img
fastboot boot boot-8gb.img
# 或刷入当前槽位 (boot_a / boot_b)
fastboot flash boot_a boot-8gb.img
```

## 开发记录与许可证

子系统记录见 [porting.toml](porting.toml)。采用 [BSD-2-Clause-Patent](LICENSE) 许可证。
