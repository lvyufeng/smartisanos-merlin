# smartisanos-merlin

面向 Redmi 10X 4G（`M2003J15SC` / `merlin`）的 Smartisan OS 8.5.3 移植实验仓。
首版在真机上停留在 Redmi 标志，重新格式化数据分区后仍未进入桌面。构建、签名验证、SELinux 策略编译和静态 VINTF 检查已完成。当前版本仅用于开发，不能作为日用系统。

[构建说明](BUILD.md) 介绍如何用自备的原厂镜像在 Linux 上组合并验证实验镜像。仓库不提供可直接刷入的固件。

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
