# 构建说明

本文说明如何在隔离的 Linux ext4 工作区用纯软件方式构建 Android 11 merlin 到 SmartisanOS 8.5.3 的实验组合。alpha04 使用首版 TWRP01 已推进到真机枚举 Android ADB 的阶段，历次 ADB 检查均显示 unauthorized，屏幕一直黑屏，尚未确认系统启动完成或进入锤子桌面。所有写入仅限 `$WORK` 的新工作区和工作副本，不能触碰 `donor/`、`stock/` 原始镜像，不关闭 AVB 或 SELinux，不承诺可启动，刷机和硬件验收不在本文范围。
## 国行 Android 12 启动组件对照

alpha04 以 alpha03 的文件系统为起点，在系统根目录补上 `second_stage_resources`。保留国行 V12.5.7.0.RJOCNXM 的 vendor 和 R2 的 Android 11 用户空间，使用原机 V13.0.1.0.SJOCNXM 的 boot 和 dtbo。

真机回读时，alpha04 的 system、product、vendor、boot 四项 SHA-256 与构建输入或产物一致，recovery 一项使用首版 TWRP01 时 SHA-256 回读匹配。生成器默认使用原有挂载表配置，TWRP01 可用，但可能自动挂载 `/data`。原始 alpha04 附带的 recovery 是加入 `TW_SKIP_ADDITIONAL_FSTAB := true` 的诊断版 TWRP02，实测出现循环且未出现 ADB，不推荐使用。

首版 TWRP01 在本次测试期间一直保留。从首版 TWRP01 启动系统后约 15 秒首次枚举到 Android ADB，Android USB 接口连续在线 48 分 05 秒，历次 ADB 检查均显示 unauthorized，屏幕一直黑屏。回到 FASTBOOT 后再次进入首版 TWRP，pstore 为空。未获授权前尚不能确认系统启动完成或锤子桌面。此前的两次内核记录均为 PID 1 退出状态 127 后内核崩溃，分别发生在约 1.22 秒和 0.94 秒，未取得精确的失败原文。

[Android 12 的第一阶段 init](https://github.com/aosp-mirror/platform_system_core/blob/android-12.0.0_r34/init/first_stage_init.cpp) 为第二阶段资源挂载 tmpfs。[SwitchRoot](https://github.com/aosp-mirror/platform_system_core/blob/android-12.0.0_r34/init/switch_root.cpp) 将挂载移至新根，移动失败会触发致命错误。国行 Android 12 的 system 根目录有 `second_stage_resources`，原厂 Android 11 和本项目的 R2 文件树均缺少它。这个差异可以解释一个可能的失败点，目前没有获得对应的致命错误原文。

在完成下文的系统组合后、卸载可写工作副本前，可用以下步骤重现本次实验。仅用于这个 Android 12 启动组合。令 `SRC` 指向已核验且只读挂载的国行 Android 12 原厂 system 镜像根目录，`DST` 指向刚组合好的专用可写镜像根目录。两个变量都应是独立挂载点的绝对路径。

```sh
(
set -eu
: "${SRC:?}" "${DST:?}"
test "$SRC" != / && test "$DST" != / || exit 1
mountpoint -q "$SRC" && mountpoint -q "$DST" || exit 1
findmnt -n -o OPTIONS --mountpoint "$SRC" | grep -Eq '(^|,)ro(,|$)' || exit 1
findmnt -n -o OPTIONS --mountpoint "$DST" | grep -Eq '(^|,)rw(,|$)' || exit 1
grep -qx 'ro.product.system.device=merlin' "$SRC/system/build.prop"
grep -qx 'ro.smartisan.version=8.5.3-202207181710-user-drw' "$DST/system/build.prop"
s="$SRC/second_stage_resources"
d="$DST/second_stage_resources"
test -d "$s" && test ! -L "$s" && test ! -e "$d" && test ! -L "$d" || exit 1
entry=$(find "$s" -mindepth 1 -print -quit)
test -z "$entry" || exit 1
cp -aT -- "$s" "$d"
ls -ldZ -- "$s" "$d"
)
```

实测原件为空目录，属主及属组均为 root，权限 0755，标签为 `u:object_r:tmpfs:s0`。卸载后复查 ext4，再生成新的哈希树和签名。若使用单独签名的开发版 recovery，传入打包工具的临时基线目录也需要放入同一份 recovery，使顶层签名链引用正确的公钥。

## 诊断 Recovery

使用 [TWRP 12.1 源码清单](https://github.com/minimal-manifest-twrp/platform_manifest_twrp_aosp/tree/6dc117d9cbd08430daa16db2013560e1c4017fa8)和 [MT6768 设备树](https://github.com/surblazer/twrp_device_xiaomi_merlin/tree/9eca6361e00d4d783bac01554c4aa5a0574b91b4)的工作副本。原设备树的产品名、super 容量和预编译硬件组件不能照搬。用自备的国行 V13.0.1.0.SJOCNXM 原厂 recovery 解包出 `kernel`、`dtb`、`recovery_dtbo`，三者放在同一输入目录。先核对 boot header v2、2048 字节页和原厂 64 MiB 分区，确认重新封装的原始内容与原件一致。

`python3 recovery_tree.py TREE STOCK OUT` 在新目录中替换上述文件并校正基础配置。它只准备设备树。首次实测还排除了社区树中的第三方解密组件和数据分区挂载项，按原机 USB 控制器配置了启动脚本。构建目标为 `twrp_merlin-eng` 的 `recoveryimage`。工程固件仅限自有测试机调试使用，本仓不分发厂商镜像、私钥或已编译 Recovery。

## 启动阶段诊断

`boottrace.py` 是 alpha05 新增的启动阶段诊断生成器，只用于诊断。在仓库根目录运行 `python3 -B boottrace.py > merlin-boottrace.rc`，该命令只生成文本 init 脚本，标记由打包后手机上的 init 写入，标记只表示对应状态曾经出现。打包前将生成文件放到系统工作副本的 `/system/etc/init/` 逻辑路径，属主和属组设为 0:0，权限设为 0644，标签设为 `u:object_r:system_file:s0`，并用 `host_init_verifier` 检查。脚本只包含 56 个固定事件和服务状态以及固定阶段标记，标记仅写入 `/cache/merlin-alpha05/`，不含日志，也不修改认证配置。首次测试须使用独立 `/cache`，且 `/cache/merlin-alpha05/` 在启动前不存在。已有标记不能说明当前状态，多次启动的标记会相互混合，权限或挂载问题可能导致标记缺失。

alpha05 启动 Android 后通过 ADB 仍无法确认启动完成，屏幕仍黑屏，按键可进入 TWRP，使用独立 `/cache` 时没有标记。排查发现坚果 R2 系统根中的 `/cache` 是指向 `/data/cache` 的符号链接，红米 10X 4G 国行 Android 11 和 Android 12 两版原厂 system 的该处均为目录，vendor fstab 将 `/cache` 指向独立的 ext4 分区。

alpha06 相对 alpha05 仅在新的离线可写副本中核准该链接后，以原厂 R 系统的空目录替换链接。替换时不跟随链接，保留 `uid=1000`、`gid=2001`、权限 `0770` 和 SELinux 标签 `u:object_r:cache_file:s0`，并应在生成镜像前核验。原件只读，路径不符就停。诊断代码仍使用 `/cache/merlin-alpha05/` 作为标记目录。恢复真实 `/cache` 目录后实机仍黑屏，从 TWRP 读到该目录下 27 个标记，说明标记已可见，黑屏未因此修复，根因仍未确定。

按文件最近 mtime 相对最早值还原 alpha06 的标记时序，时间单位为秒，精度只到秒。第 1 秒出现 APEX ready 和 MTK 显示服务 running，第 3 秒 bootanim running，第 5 秒 stopped，第 7 秒主副 Zygote、netd、SurfaceFlinger 均为 restarting，第 11 秒四者都留下 running 标记。未出现 `sys.boot_completed=1`、`dev.bootcomplete=1` 或 `service.bootanim.exit=1`。实机 init 配置显示，主 Zygote 的 onrestart 会重启 netd 和 SurfaceFlinger，netd 重启两个 Zygote，SurfaceFlinger 或副 Zygote 重启主 Zygote。这些依赖可造成级联重启，目前不能确定首个异常进程。标记只表示对应状态曾出现，最近 mtime 会丢失重复写入和同一秒内的先后关系，现有数据不足以判断启动完成或确定根因。

alpha07 改用开发诊断，用于在启动阶段采集固定标记。生成方式为在仓库根目录运行 `python3 -B crashtrace.py > merlin-boottrace.rc`，输出取代前一次的 `merlin-boottrace.rc`。该命令会覆盖已有同名文件，建议在独立工作副本中执行。生成脚本在测试系统上启动 17 个内建 logcat 进程，覆盖 15 类系统异常和 ctrl、live 两个对照，超时时间为 80 秒。其中 ctrl 为预期无命中的超时对照，live 为匹配任一筛选消息的正对照，两者均可能启动失败。脚本只让 init 向 `/cache/merlin-alpha07` 写入固定为 1 的标记，不保存原始日志。测试前须确认 `/cache/merlin-alpha07` 不存在，已有标记会与本次结果混合。运行期间会增加设备负载，该诊断仅用于开发阶段。

`begin` 表示本轮诊断开始，`server-N` 中的 N 为 1 到 4，对应 `sys.system_server.start_count`，`complete` 表示 init 曾观察到 `sys.boot_completed=1`，仍需单独核验锤子桌面是否在前台，`end-KIND` 表示 KIND 对应的 logcat 进程结束，KIND 指 15 类系统异常之一或 ctrl、live 对照。判断是否命中需按各进程退出时间并结合两个对照推断，启动失败或超时均可导致停止，不能把所有提前停止都解释成命中。

## 准备
- `$WORK` 是新工作区的绝对路径，不要复用旧工作区或使用符号链接，以下命令在公共仓库根目录执行。
- `donor/` 放 R2 原始的 `system.img`、`system_ext.img`、`product.img` 三个 ext4 镜像。
- `stock/` 放国行 V12.5.7.0.RJOCNXM 的 `boot.img`、`dtbo.img`、`recovery.img`、`vbmeta_vendor.img`、原始 `vendor.img`、`system.img` 和解包后的 `vendor/` 目录。
- `$WORK/dynamic_partitions_op_list` 放在工作区根目录。
- PATH 中备好 Android 的 `avbtool`、`lpmake`、`fec` 及所需动态库，另需 `openssl` 和 e2fsprogs 的 `resize2fs`、`e2fsck`。

## 构建与卸载
先校验工作目录，再在子 shell 中生成自有 RSA 4096 密钥并导出公钥。`$WORK/keys` 必须全新，已存在会失败拒绝，勿输出或提交密钥内容。

```sh
test -n "$WORK" && test "${WORK#/}" != "$WORK" && test "$WORK" != "/" && test -d "$WORK" && test ! -L "$WORK" || exit 1
(
set -eu
umask 077
mkdir "$WORK/keys" || exit 1
openssl genrsa -out "$WORK/keys/root.pem" 4096 || exit 1
openssl genrsa -out "$WORK/keys/system.pem" 4096 || exit 1
avbtool extract_public_key --key "$WORK/keys/system.pem" --output "$WORK/keys/system.avbpubkey"
) || exit 1
```
只在全新副本上扩大 system 工作镜像。先确认 `$WORK/system.img` 不存在且不是符号链接，再复制，不能对原始镜像执行。

```sh
test ! -e "$WORK/system.img" && test ! -L "$WORK/system.img" || exit 1
set -eu
cp --reflink=never "$WORK/donor/system.img" "$WORK/system.img"
truncate -s $((1075200 * 4096)) "$WORK/system.img"
resize2fs "$WORK/system.img" 1075200
e2fsck -f -y -E unshare_blocks "$WORK/system.img" || test $? = 1
```
建立空挂载点并进入独立 mount namespace。`view` 为唯一可写挂载，`ext` 和 `mtksys` 只读。

```sh
mkdir -p "$WORK/view" "$WORK/ext" "$WORK/mtksys"
sudo env WORK="$WORK" unshare --mount --propagation private bash
```
在新的 root shell 中执行以下命令。出错后退出该私有挂载命名空间，丢弃失败的工作副本。需要调试时自行给 `compose.py` 追加 `--adb`，它保留主机认证。manifest 有片段时全部传给 `interfaces.py`。最后普通卸载并确认挂载消失，不要使用 lazy unmount。

```sh
set -eu
mount -t ext4 -o loop,rw,nosuid,nodev,noexec "$WORK/system.img" "$WORK/view"
mount -t ext4 -o loop,ro,noload,nosuid,nodev,noexec "$WORK/donor/system_ext.img" "$WORK/ext"
mount -t ext4 -o loop,ro,noload,nosuid,nodev,noexec "$WORK/stock/system.img" "$WORK/mtksys"
python3 compose.py "$WORK/view" "$WORK/ext" "$WORK/mtksys" --apply
python3 interfaces.py "$WORK/stock/vendor/etc/vintf/compatibility_matrix.xml" \
  "$WORK/view/system/etc/vintf/manifest.xml" \
  "$WORK/view/system/system_ext/etc/vintf/manifest.xml"
umount "$WORK/mtksys" && umount "$WORK/ext" && umount "$WORK/view" || exit 1
! mountpoint -q "$WORK/mtksys" && ! mountpoint -q "$WORK/ext" && ! mountpoint -q "$WORK/view" || exit 1
exit
```

## 展开式 APEX（实验分支）
R2 的 `system/apex` 提供展开目录，红米 vendor 却声明 `ro.apex.updatable=true`。[Android 11 的 init](https://github.com/aosp-mirror/platform_system_core/blob/android-11.0.0_r48/init/mount_namespace.cpp) 在此配置下跳过展开目录的激活。由于 [product 属性最后加载](https://github.com/aosp-mirror/platform_system_core/blob/android-11.0.0_r48/init/property_service.cpp)，可以在 product 工作副本中将该值设为 `false`。这项改动保留 AVB 和 SELinux。alpha03 离线检查确认了属性覆盖，实机仍卡在 Redmi 标志，尚无运行时属性读数。

已知 `donor/product.img` 为 Android 11 ext4 shared_blocks。必须使用全新工作副本 `$WORK/product-03.img`，先确认它不存在且不是符号链接，原始镜像保持只读。

```sh
test ! -e "$WORK/product-03.img" && test ! -L "$WORK/product-03.img" || exit 1
set -eu
cp --reflink=never "$WORK/donor/product.img" "$WORK/product-03.img"
truncate -s $((57400*4096)) "$WORK/product-03.img"
resize2fs "$WORK/product-03.img" 57400
e2fsck -f -y -E unshare_blocks "$WORK/product-03.img" || test $? = 1
```

`e2fsck` 只应返回 0 或 1。重新进入私有挂载命名空间，将已合并的 system 挂成只读，product 副本挂成可写。出错后退出该命名空间并丢弃失败的工作副本。

```sh
mkdir -p "$WORK/product-work"
sudo env WORK="$WORK" unshare --mount --propagation private bash
```

以下步骤在此 shell 内执行。

```sh
set -eu
mount -t ext4 -o loop,ro,noload,nosuid,nodev,noexec "$WORK/system.img" "$WORK/view"
mount -t ext4 -o loop,rw,nosuid,nodev,noexec "$WORK/product-03.img" "$WORK/product-work"
python3 apex_config.py "$WORK/view" "$WORK/product-work"
umount "$WORK/product-work" && umount "$WORK/view" || exit 1
! mountpoint -q "$WORK/product-work" && ! mountpoint -q "$WORK/view" || exit 1
exit
```

确认挂载消失并退出命名空间后，检查 product 工作副本。

```sh
e2fsck -fn "$WORK/product-03.img" || exit 1
```

## 打包与检查
确认挂载已消失并退出命名空间后，先跑只读检查，通过后再打包。`pack.py` 按位置接收 stock、工作镜像、product、op list、keys 和必须不存在的输出目录。初版原始参数保留作对照。展开式 APEX 分支只把 product 换成 `$WORK/product-03.img` 并写入独立输出目录，可以按需选择其中一条路线，所选输出目录须全新。

```sh
e2fsck -fn "$WORK/system.img" || exit 1
set -eu
# 初版对照（保留原始参数）
python3 pack.py "$WORK/stock" "$WORK/system.img" "$WORK/donor/product.img" \
  "$WORK/dynamic_partitions_op_list" "$WORK/keys" "$WORK/out"
python3 layout.py "$WORK/dynamic_partitions_op_list" "$WORK/out"
# 展开式 APEX 实验分支
python3 pack.py "$WORK/stock" "$WORK/system.img" "$WORK/product-03.img" \
  "$WORK/dynamic_partitions_op_list" "$WORK/keys" "$WORK/out-apex"
python3 layout.py "$WORK/dynamic_partitions_op_list" "$WORK/out-apex"
python3 -m unittest discover -v
```
以上只完成纯软件构建与静态、单元检查，不替代真机验证。AVB 与 SELinux 保持启用，原始镜像不得修改，不能保证设备可启动，硬件验收另行进行。自动验证需等用户在设备上确认调试授权，仅 ADB 未授权不足以确认桌面。

## alpha11-14 工程试验说明

- 本节记录国行 Redmi 10X 4G（M2003J15SC）的工程试验，alpha11-14 均在前文基线上增量修改。以下内容非发布版，不宣称桌面启动成功。
- `compose.py` 修正 R2 `media.settings.xml` 的重复行，指向 merlin 的 `/vendor/etc/media_profiles_V1_0.xml`。
- alpha13 只读访问温区标签，不提供 R2 专属温度传感器。
- alpha14 仅在可写副本中，使用同一国行 R `V12.5.7.0.RJOCNXM` 只读 system 源的 `system/lib64/libsensorservice.so`、`system/bin/lmkd`、`system/etc/init/lmkd.rc` 原位替换对应文件，并保留原有 SELinux 标签、权限和属主。
- `trial14.py` 的 `rc`、`fc`、`cil` 是工程诊断与适配片段。`cil` 另需 `signalprobe.py` 的 `cil`，两者各只添加一次。`fc` 安装到 `plat_file_contexts`，更新策略摘要并联合验证。
- `trial14.py` 的 `rc` 仅限一次诊断，受限启动错误只写入 `/cache`，启动完成会停止详细日志服务，消息可能有多行。
- 重复信号和 420 秒未完成是两条独立的 `reboot recovery` 请求条件。前者典型为启动后前 60 秒内捕获两条致命信号，再等待 150 秒。后者为启动后 420 秒仍未完成。计时基于服务停止，探针异常退出也可能误判。启动完成会阻止这两条规则继续请求重启。
- 正式版需移除探针和诊断权限，保留设备适配后重新签名，验证 AVB 并回读实机分区。开源仓库仅收录代码和说明，原厂二进制和设备日志留在本地受控环境。

## alpha15 与 alpha16 的启动验证

alpha14 的传感器服务仍调用锤子扩展接口导致崩溃。alpha15 用 `python3 -B trial15.py plan` 核对 8 个目标。国行 V12.5.7.0.RJOCNXM 只读底包中，系统库取自 `system/lib` 和 `system/lib64`。扁平 VNDK 目标的库取自 `system/apex/com.android.vndk.current.apex` 中 `apex_payload.img` 根目录下的 `lib` 和 `lib64`。两边分别替换传感器接口 2.0 和 2.1，核对元数据与散列。实机越过传感器异常后，因特权权限缺项反复重启。

alpha16 在 enforce 下按分区核对 `framework-res.apk` 声明、`priv-app` 申请、`etc/permissions` 与 `etc/sysconfig` 的原有允许及拒绝。经人工复核后在同一分区内用 `printf '%s\n' '[["com.example.app", "com.example.permission.EXAMPLE"]]' | python3 -B trial16.py deny` 从标准输入 JSON 二元列表生成仅含拒绝项的补充 XML。

静态发现为 system 301 项、system_ext 8 项、product 0 项，拒绝项可能损失功能，待验收 Android 启动与锤子桌面，诊断版沿用自动回 Recovery 的条件。
