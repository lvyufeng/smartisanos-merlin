# smartisanos-merlin

面向 Redmi 10X 4G（`M2003J15SC` / `merlin`）的 Smartisan OS 8.5.3 移植实验仓。
项目仍在实验中，尚未验证开机。阶段目标是在真机上运行 SmartisanSystemUI 和桌面。

## 基线与范围

- 目标机为 merlin，非 A/B 动态分区。
- 移植来源为 R2 darwin `8.5.3-202207181710-user-drw`，Android 11。参考包 MD5 为 `afb56dfbfc4f7e51e5c18525125c8423`。索引为 <https://sm.cashewteam.top/>。
- 目标底包为 `V12.5.7.0.RJOCNXM`，Android 11。索引为 <https://xmfirmwareupdater.com/miui/merlin/stable/V12.5.7.0.RJOCNXM/>。
- 不混搭 MIUI 13 的 SDK31 vendor。framework、HAL 与 vendor 接口代际不一致会影响启动和硬件兼容。

## 为什么不照搬 vendor

参考包的 vendor 面向 R2 darwin。它依赖 R2 的硬件、固件和内核接口。merlin 的硬件平台、HAL 和驱动不同。整段照搬会破坏开机、显示、通话和传感器等功能。它还会带入不需要的闭源二进制。因此继续使用 merlin 的 Android 11 vendor 作为基线。适配以框架和应用层为主，不整段套用参考包 vendor。

## system_ext 如何并入

R2 的参考包包含独立 system_ext 镜像。merlin 没有独立 system_ext 分区。Android 11 与 12 的国行 merlin 在 super 内都只有 system、vendor、product 三个动态分区。`/system_ext` 指向 `/system/system_ext`。因此不能直接照搬 R2 的 system_ext 镜像。要把所需内容合并进红米 system 的 `/system/system_ext`，也不要新建独立分区。合并时以目标底包为底，只补入 SmartisanSystemUI、桌面和必需的库、权限、overlay 与资源。冲突项优先保留目标内容。确需覆盖时使用受控 overlay 或明确补丁。合并后检查 manifest、文件权限、SELinux 标签和 system 镜像元数据。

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
