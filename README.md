# smartisanos-merlin

面向 Redmi 10X 4G（`M2003J15SC` / `merlin`）的 Smartisan OS 8.5.3 移植实验仓。
已完成移植镜像构建、签名验证、SELinux 策略编译和静态 VINTF 检查。alpha06 真机仍黑屏且未确认启动完成，锤子桌面尚未进入，当前版本仅用于开发。

[构建说明](BUILD.md) 介绍如何用自备的原厂镜像在 Linux 上组合并验证实验镜像。仓库不提供可直接刷入的固件。

## 实机进度

| 组合 | 实机结果 |
| --- | --- |
| alpha02，国行 Android 11 启动组件 | 停留在 Redmi 标志，重新格式化数据分区后表现相同 |
| alpha03，按展开式 APEX 设置 product 属性 | 写入完成，仍停留在 Redmi 标志 |
| alpha03，换回国行 Android 12 的 boot 和 dtbo | 约 62 秒后自动回到 FASTBOOT |
| alpha04，补上 system 根的 `second_stage_resources`，搭配国行 Android 12 的 boot 和 dtbo、Android 11 的 vendor 及首版 TWRP01 | 从恢复启动系统后 15 秒枚举到 Android ADB，Android USB 接口连续在线 48 分 05 秒，历次 ADB 检查均显示 unauthorized，屏幕一直黑屏。回到 FASTBOOT 后再次进入首版 TWRP，pstore 为空。锤子桌面仍未确认 |
| alpha05，加入启动阶段诊断 | 黑屏，未进入桌面。system 根 `/cache` 为指向 `/data/cache` 的符号链接，使用独立 `/cache` 时未观测到标记 |
| alpha06，按国行原厂恢复真实 `/cache` 目录 | 仍黑屏，未进入桌面。从 TWRP 读到 `/cache/merlin-alpha05/` 下 27 个标记 |

alpha06 的 27 个标记中未见启动完成标记，Zygote、netd 和 SurfaceFlinger 存在级联重启可能，不能确定首个异常进程。完整时序、重启依赖和标记局限见 [构建说明的启动阶段诊断](BUILD.md#启动阶段诊断)。

从国行 Android 12 内核留存的记录中读到 `Attempted to kill init! exitcode=0x00007f00`。先前两次运行分别在约 1.22 秒和 0.94 秒时 PID 1 退出 127，内核随后崩溃，未取得精确的失败原文。退出状态 127 无法单独说明原因。移植版和原厂 Android 11 的动态链接器离线检查均能列出 init 的依赖。

## 恢复环境实测

国行 Redmi 10X 4G 上的首版 TWRP01 工程版（TWRP 3.7.1_12-0）已启动，恢复环境 ADB 可用，SELinux 为 Enforcing。alpha04 的 system、product、vendor、boot 四项 SHA-256 真机回读均与各自构建输入或产物一致，单独换回的 TWRP01 recovery 真机回读也与构建产物一致。未验证触控、解密、备份与还原。工程版提供维护权限，只宜接入受信任的调试主机。

首版 TWRP01 会自动导入 vendor 的挂载表，实测自动挂载了 /data，随后已卸载。alpha04 原始附带的 recovery 是添加 `TW_SKIP_ADDITIONAL_FSTAB := true` 的诊断版 TWRP02，在同一系统上实测出现循环且未出现 ADB，仅换回首版 TWRP01 后 ADB 恢复。现有结果尚不能确定根因。生成器默认不再强制加入该开关。alpha03 先前有一次从 TWRP 启动系统的测试，USB 断开后没有自动返回，仍需按键干预。

选择恢复镜像时应同时核对制造商、型号、平台及分区布局。[Team Win 的同名 merlin 条目](https://www.twrp.me/motorola/motorolamotogturbo.html) 对应 Motorola Moto G Turbo，不能用于这台红米。

## 只读验收

在连接测试机的 Linux 主机上准备 Python 3.10 以上版本以及 Android Platform Tools。把下方示例中的 `usb:1-5` 换成目标机实际的 USB 物理端口。脚本不会重启、刷写或清空手机。

```sh
python3 bootcheck.py --usb usb:1-5 --goal desktop --timeout 180
```

| `--goal` | 退出码为 0 的条件 |
| --- | --- |
| `fastboot` | 该端口的 Fastboot 返回产品代号 `merlin` |
| `twrp` | 代号匹配，处于恢复模式且读到 TWRP 版本 |
| `desktop` | 连续三次确认系统启动完成，版本为 8.5.3，`com.android.systemui` 正在运行，默认 HOME 和前台应用均为 `com.smartisanos.launcher` |

脚本输出 JSON 行。超时、设备不匹配及持续未授权都会以非零状态退出。普通 Recovery 无法通过 TWRP 检查。产品代号只用于判断运行状态，不能单独证明硬件型号或镜像兼容性。

`python3 pstore_summary.py < console.log` 可对有权读取的内核启动记录做本地统计。它最多分析前 16 MiB，只报告固定类别的命中行数、总行数和截断标记。不要把原始日志提交到仓库。

alpha05 诊断生成器只在 `/cache/merlin-alpha05/` 创建固定阶段标记，由打包后手机上的 init 写入，标记只表示该状态曾出现。`python3 -B boottrace.py` 只生成文本。建议在独立工作副本的仓库根目录运行 `python3 -B crashtrace.py > merlin-boottrace.rc` 生成 alpha07 诊断 init 脚本，避免覆盖已有记录。脚本在测试系统启动 17 个内建 logcat 进程，覆盖 15 类系统异常和 ctrl、live 两个对照，80 秒超时，仅由 init 向 `/cache/merlin-alpha07` 写入固定为 1 的标记，不保存原始日志。alpha07 是新的实验诊断，标记含义和局限见 [构建说明的启动阶段诊断](BUILD.md#启动阶段诊断)。

## 单次启动验证

从已确认型号的 TWRP 开始，`python3 verify_cycle.py --usb usb:1-5` 默认只读取两份 ramoops 记录并输出类别计数。请将示例端口换成测试机实际端口。没有可读记录会返回 `no-records` 和非零退出码。

加上 `--start-system` 将从 TWRP **重启一次**并检查桌面。再加 `--recover` 时，若设备退回 FASTBOOT，工具会复核产品代号并尝试一次重启至 Recovery。该操作依赖 bootloader 支持。USB 完全消失、按键干预、需要手动授权等情况仍可能需要人工处理。取回日志后本轮桌面验证仍计为失败。脚本不会自动刷写分区或擦除数据。

可用 `python3 -B -m unittest -q test_port test_bootcheck test_verify_cycle test_recovery_tree test_boottrace test_crashtrace` 离线运行测试。模拟 USB 状态和恢复环境生成器的测试不需要连接手机。

## 基线与范围

- 目标机为 merlin，非 A/B 动态分区。
- 移植来源为 R2 darwin `8.5.3-202207181710-user-drw`，Android 11。参考包 MD5 为 `afb56dfbfc4f7e51e5c18525125c8423`。索引为 <https://sm.cashewteam.top/>。
- 目标底包为 `V12.5.7.0.RJOCNXM`，Android 11。索引为 <https://xmfirmwareupdater.com/miui/merlin/stable/V12.5.7.0.RJOCNXM/>。
- 不混搭 MIUI 13 的 SDK31 vendor。framework、HAL 与 vendor 接口代际不一致会影响启动和硬件兼容。

## 为什么不照搬 vendor

参考包的 vendor 面向 R2 darwin。它依赖 R2 的硬件、固件和内核接口。merlin 的硬件平台、HAL 和驱动不同。整段照搬会破坏开机、显示、通话和传感器等功能。它还会带入不需要的闭源二进制。因此继续使用 merlin 的 Android 11 vendor 作为基线。适配以框架和应用层为主，不整段套用参考包 vendor。

## system_ext 如何并入

国行 merlin 的 Android 11 和 12 在 super 内都有 system、vendor、product 三个逻辑分区。`compose.py` 从 R2 的 system 工作副本开始，将 R2 独立 system_ext 镜像的内容合入 `/system/system_ext`，并从红米系统复制根目录的 `/system_ext` 链接。脚本保留 SmartisanSystemUI、桌面及启动类路径，按目录排除部分高通专用服务。`ciltrim.py` 仅移除与红米策略冲突的 11 条供体授权。修改后还需重新编译完整策略、检查 VINTF 和验证镜像。

## 备份与回滚

安全做法是先完整备份 `boot`、`dtbo`、`vbmeta`、`super` 等关键分区，并保留原厂固件。备份放在设备外，且不要入库。备份后确认可以恢复，回滚才可靠。出现启动失败或崩溃循环时，可以通过原备份回到改动前状态。回滚后先排查原因，再决定下一步。只操作测试机。

## 阶段验收

- 真机正常启动进入系统，无启动循环，重启后可复现。
- SmartisanSystemUI 正常工作。状态栏、通知、快捷设置和最近任务可以交互。无持续崩溃或黑屏。
- Smartisan 桌面可作为默认主屏。应用启动、图标、文件夹、壁纸和重启后的主屏状态正常。
- 目标底包的通话、移动网络、Wi-Fi、蓝牙、音频、相机、传感器与存储无明显回归。
- 未在真机复现的结论不计入验收。失败时保留脱敏复现步骤和已回滚版本。

## 许可与仓库边界

仓库将发布适配代码、构建工具、文档和 Git 规则。仓库不提交 ROM、用户数据、环境信息、签名密钥或刷写命令。仅本仓自主编写的代码采用 MIT 许可，许可见 LICENSE。参考包、MIUI、Smartisan OS 与厂商二进制归各自权利人所有，不在该许可范围内。本项目是独立社区实验，未获原厂授权、认可或支持。
