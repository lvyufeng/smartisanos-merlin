# 构建说明

本文说明如何在隔离的 Linux ext4 工作区用纯软件方式构建 Android 11 merlin 到 SmartisanOS 8.5.3 的实验组合。目前真机停在 Redmi 标志，未进桌面，启动未验证。所有写入仅限 `$WORK` 的新工作区和工作副本，不能触碰 `donor/`、`stock/` 原始镜像，不关闭 AVB 或 SELinux，不承诺可启动，刷机和硬件验收不在本文范围。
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
以上只完成纯软件构建与静态、单元检查，未验证启动。AVB 与 SELinux 保持启用，原始镜像不得修改，不能保证设备可启动，硬件验收另行进行。
