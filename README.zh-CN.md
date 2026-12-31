# 小米平板 6S Pro 12.4 · iPadOS 27 双系统

[English](README.md)

`ipados27-dual` 配置适用于已有独立 `darwin` 分区的小米平板 6S Pro 12.4。B 槽无背景菜单倒计时 5 秒后自动进入 iPadOS 27.0.1。要进 HyperOS，请在倒计时内按音量加选中 **Android**，再短按电源键确认。[R3 系列旧构建](docs/r3-handoff.md)的数据卷绑定错误，请勿安装。

- [目录与开发入口](docs/project-layout.md)列出各模块、补丁顺序和离线检查。运行 `python3 -B scripts/check-tablet-suite.py --list` 可以查看测试列表。
- [图形配置](patches/tablet-gpu/series.toml)按功能分六级。R26E 全部图形功能选择 `SHENG_GRAPHICS_PROFILE=transitions`，已有连续版本开关仍可用。
- [小米 13 对齐规则](docs/fuxi-port.md)以 `58bfdad` 为基准。[290 个同名路径](docs/fuxi-files.tsv)和[驱动内部 1,194 个文件](docs/fuxi-driver-files.tsv)分别标明用途与差异。
- 板级内核补丁统一放在 [patches/xnu](patches/README.md)。iPadOS 27 使用与小米 13 同名的 [series](patches/xnu/series)，按平板原顺序加载 9 个共用补丁和 26 个平板补丁。其他系统在同一目录中保留各自的清单。
- [双系统构建](docs/r1-build.md)和[菜单核验](docs/dual-menu.md)需要本机原始备份。公开仓库不附带系统镜像、设备身份或账户材料。
- [GPU](docs/tablet-gpu.md)、[纹理与壁纸](docs/tablet-graphics.md)、[触控与亮度](docs/tablet-input.md)、[无线网络](docs/tablet-network.md)和[启动自检](docs/tablet-selfcheck.md)各有主机检查说明。
- [手动亮度与唤醒恢复](docs/tablet-input.md#manual-brightness)使用独立的 `ShengBacklight.dylib`。iPadOS 决定目标亮度，B1 适配系统请求，驱动负责写入和核对两路背光。
- [Apple 账户、App Store、iCloud 和推送](docs/apple-services.md)已验证 Apple 账户双重认证登录、重启后保持登录、免费 App Store 应用的购买、下载、安装和启动，以及照片 iCloud 同步；AppSync、受保护应用的 FairPlay 解密、健康同步的设备端到端加密限制以及其余 iCloud 和 APNs 检查见该页说明。

**保护双系统分区。** 使用上面的双系统构建流程。不要执行上游 macOS 的单系统安装或格式化命令，也不要向 Android 的 `userdata` 写入 iPadOS。

## 如何查一个同名文件

先看[驱动选择](drivers/README.md)、[补丁顺序](patches/README.md)或[脚本入口](scripts/README.md)。在仓库根目录运行以下命令即可查到具体文件。平板仓库的子模块需要已就绪。

```sh
python3 -B scripts/fuxi/alignment.py --explain scripts/build-qca-bluetooth.py
```

`usage` 表示这条路径是否被平板采用，`local_reference` 指出平板真正使用的实现或说明，`reason` 解释选择，`change_note` 解释增删改。上例的手机脚本只供对照，平板使用 [builders 下的版本](scripts/builders/build-qca-bluetooth.py)。新增平板适配优先写在单独文件中，必须改同名文件时写明原因。

## 版本记录

[R26E 竖屏转场](docs/r26e-transitions.md) · [R26D 竖屏合成](docs/r26d-portrait.md) · [R26 交互](docs/r26-interaction.md) · [R25 合成](docs/r25-compositor.md) · [R24](docs/r24-device.md) · [R23](docs/r23-device.md) · [R22](docs/r22-on-device.md) · [R21](docs/r21-query.md) · [R20](docs/r20-performance.md)

<details>
<summary>R5 至 R19 版本记录</summary>

**R19** 是 16 GiB 机型的[图形优化与监控候选版](docs/r19-monitoring.md)。补全内屏直出查询，复用图层资源分配方案，减少显存描述表和 Metal 资源回收时的临时分配。保留 10 GiB 内核窗口。已完成离线构建，启动、锁屏稳定性和实际帧时间待测。

**R18A** 仅用于 16 GiB 版小米平板 6S Pro。内核窗口扩大到 10 GiB，实机测得 XNU 管理 10,072.5 MiB。新增 [USB 性能监控、恢复日志对照与卡死排查](docs/r18-monitoring.md)。系统明确拒绝缺少硬件支持的请求，窗口外内存暂不分配。保留 R17 的 200 毫秒 GPU 提速时间和 R16 内屏参数。

**R17** 将[输入后的 GPU 提速时间](docs/r1-build.md#r17-gpu-input-window)从 100 毫秒延长到 200 毫秒，覆盖翻页和惯性滚动的起始阶段。保留 R16 内屏参数、最高频率和温控。主机测试只验证调频请求，实际帧率待测。

**R16** 更新了[内屏参数](docs/r1-build.md#r16-internal-display)。按小米面板配置上报 294 PPI 和 33 点圆角。背景和天气质量采用 M5 原值。应用资源可回退到 iPad16,5，主型号、图形运行库和内存范围保持不变。

**R15** 已在小米平板上启动。[实机验收](docs/r1-build.md#r15-device-results)确认窗口可以缩小或并排使用，Apple Pencil 设置页可见。触控驱动仍会过滤笔数据。隔空投送双向发现均未通过，自动亮度暂缓处理。

**R14** 统一为 [13 英寸 iPad Pro（M5）Wi-Fi 版的显示信息](docs/r1-build.md#r14-tablet-integration)，接入系统环境光传感器并启用 AWDL。驱动只上报照度，由 iPadOS 决定亮度。菜单仍在 5 秒后进入 iPadOS。系统自动亮度、蓝牙搜索和隔空投送需分别实测。

**R13** 加入[蓝牙并行搜索调度、环境光调光、USB-C 显示器检测和带唤醒保护的待机](docs/r1-build.md#r13-hardware-checks)。此版尚不输出外屏画面，休眠时启动核心保持供电。倒计时 5 秒后仍进 iPadOS。

**R12** 已实测 USB 识别和沿用原信任重连，AirPods 在配对模式下可连接。通过 USB 请求重启时曾卡住一次。[服务策略](docs/r1-build.md#r12-usb-comparison) 继续停用当前不支持的 A2 服务。在菜单按音量加再短按电源可进 Android。

**R10** 实机短按熄屏、亮屏稳定，音量条和实体音量键恢复，响度偏低。拔插后 Mac 仍看不到 iPad。Wi-Fi 开机可自动连接，出现过短时扫描失败。

**R8** 已写入 B 槽，192 MiB 完整读回一致。采用[平板音频配置与统一按键上报](docs/r1-build.md#r8-audio-and-wake)，保留 175 毫秒短按处理。音量调节、扬声器出声和短按唤醒需分开验收。

**R7** 已写入 B 槽，完整读回一致并进入 iPadOS。[启动记录](docs/r1-build.md#r7-platform-service)显示系统服务已完成匹配，扬声器也已注册。音量仍无法调节，Mac 未识别到 iPad，亮屏需要多次按键。

**R6** 开启了[双层显示](docs/r1-build.md#r6-display)。平板已进入 iPadOS，用户确认滑动明显改善、调光有效、可以截图。R5 的 1,312 次非空更新都依赖 CPU 复制。R6 的 11,315 次更新都由显示硬件直接完成，CPU 复制为零。累计次数无法代表滑动帧率。USB 识别、扬声器、音量控制和多任务仍待修复。

**R5** 修正了这台 1 TB 版 sheng 的 [J820AP 音频入口](docs/r1-build.md#r5-audio)。R4 一次到达完整锁屏，另一次停在内核指针认证报错。R4 和 R4D 的音频调用都指向了 IOAVFamily，旧镜像仅供诊断。

[R5 对照构建](docs/r1-build.md#compare-with-installed-r4)保留 R4 的运行文件、信任缓存、根策略和 Data 种子。编译和封包必须使用同一份本机种子。最终菜单中的 197 个虚函数槽位和 46 个音频调用已核验，实机 B 槽 192 MiB 完整读回一致。R5 已到锁屏且能触控。声音、USB 和熄屏唤醒需要分别验收。

</details>

<details>
<summary>上游 macOS 27.3 单系统资料，仅供对照</summary>

## 上游 macOS 资料

属于 [UniXNU](https://github.com/UniXNU/UniXNU)。小米平板 6S Pro 12.4 (`sheng`, SM8550)，基于 [UniXNU-sm8550-common](https://github.com/UniXNU/UniXNU-sm8550-common)。

主力目标：**macOS 27.3 (`26C5035r`)** (16K CPU / 4K GPU 混合页，`NativeMetal`)。
iPadOS 27 双系统说明见本页顶部。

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
| Apple 服务 | ✅ 可用 | Apple ID，App Store，AirPlay，Apple Music |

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

</details>

## 开发记录与许可证

子系统记录见 [porting.toml](porting.toml)。采用 [BSD-2-Clause-Patent](LICENSE) 许可证。
