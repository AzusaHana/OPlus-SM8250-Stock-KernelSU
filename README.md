# oplus-sm8250 内核编译工作流（不含 ReSukiSU）

用 GitHub Actions 从 OnePlusOSS 官方源码编译一加 8 / 8 Pro / 8T / 9R（SM8250，
Linux 4.19.157）的内核，并把编出来的 `Image` 换进原厂 `boot.img`。

- **仓库里不存内核源码，也不缓存**：每次构建按 `config/devices/<机型>.json` 里固定的
  仓库 / 分支 / 提交现场拉取。
- **内核里没有任何 ReSukiSU / KernelSU 代码**：没有 `drivers/kernelsu`、没有 `CONFIG_KSU*`、
  没有 execve/faccessat/stat/reboot 钩子补丁。原厂的模块签名强制校验、protobuf 协议布局
  和导出符号 CRC 都按原样保留。

## 支持的机型与代号

代号本身就决定了 ColorOS / OxygenOS，所以工作流只需要选「机型 + 代号」：

| 机型 | codename | 内核分支 / 提交 | ColorOS | OxygenOS |
| --- | --- | --- | --- | --- |
| 一加 8 | instantnoodle | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2010 | IN2013 |
| 一加 8 Pro | instantnoodlep | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2020 | IN2023 |
| 一加 8T | kebab | `oneplus/sm8250_u_14.0.0_op8t` / `846e71f2` | KB2000 | KB2001 / KB2003 |
| 一加 9R | lemonades | `oneplus/sm8250_u_14.0.0_op9r` / `b339700f` | LE2100（A-only） | LE2101（A/B） |

## 相同内核的型号会合并编译

一次编译的身份由 **内核提交 + vendor 提交 + stock config + 模块签名证书 + 补丁** 决定
（`scripts/catalog.py: kernel_key`）。其中任何一项不同，编出来的 `Image` 就不同；全同则
只需要编一次，剩下的差别只是封装哪个原厂 `boot.img`。

9 个型号实际只对应 7 次编译：

| 编译 | 型号 | 机型 / 系统 |
| --- | --- | --- |
| 1 | IN2010 + IN2020 | 一加 8 / 8 Pro ColorOS（源码、config、证书全同） |
| 2 | IN2013 | 一加 8 OxygenOS |
| 3 | IN2023 | 一加 8 Pro OxygenOS（证书与一加 8 不同） |
| 4 | KB2000 | 一加 8T ColorOS |
| 5 | KB2001 + KB2003 | 一加 8T OxygenOS（两个型号各有一份 OTA，只有 boot 不同） |
| 6 | LE2100 | 一加 9R ColorOS（A-only 包） |
| 7 | LE2101 | 一加 9R OxygenOS（A/B 包） |

> 为什么证书也算身份：原厂模块签名校验是 `CONFIG_MODULE_SIG_FORCE=y`，不同系统/机型的
> 模块签名证书不同，编进内核的证书不一样，Image 就不一样。只按分支或 config 合并会把
> 证书搞错，装上去原厂 vendor 模块会全部加载失败。

## 目录

```
.github/workflows/build.yml     机型/代号 -> 构建矩阵 -> 编译 -> 封装 boot -> 上传
scripts/plan.py                 把选中的型号按内核身份合并，输出矩阵
scripts/catalog.py              型号 -> 机型/系统/变体，kernel_key 计算
scripts/build_kernel.py         编译内核（远程取源码、打补丁、make Image）
scripts/pack_boot.py            用同一个 Image 给每个型号封装 boot.img
scripts/ota.py                  从 OTA 取单一分区（payload-dumper-go / A-only 直取）
scripts/common.py               下载、解包、打补丁等公共函数
scripts/trust.py                原厂模块签名证书信任
scripts/protocol.py             还原原厂 netlink protobuf 布局
config/devices/*.json           机型清单（源码提交、config、证书、型号与 OTA）
config/stock/<机型>/*.config    从原厂 boot 提取的 .config
config/extra.config             在 stock config 之后追加的少量 Kconfig
certs/<机型>/*.pem              原厂模块签名证书
compat/sm8250/<family>/         原厂 protobuf 描述与反射元数据
patches/                        vendor 补丁（三份）+ SM8250 兼容补丁
boot/                           放 <型号>-boot.img（见 boot/README.md）
```

## 用法

```sh
git init -b main && git add -A
git commit -m "oplus-sm8250 kernel workflow without ReSukiSU"
git remote add origin git@github.com:<你的账号>/<仓库名>.git
git push -u origin main
```

Actions → **Build oplus-sm8250 kernel** → Run workflow：

| 输入 | 说明 | 默认 |
| --- | --- | --- |
| `device` | `all` / `oneplus-8` / `oneplus-8-pro` / `oneplus-8t` / `oneplus-9r` | `all` |
| `model` | `all` 或具体代号（`IN2010`、`KB2003`…），代号决定 ColorOS/OxygenOS | `all` |

- `all` × `all`：9 个型号 → 7 个并行 job。
- 只选一个代号（例如 `IN2023`）：只跑 1 个 job。
- 选了机型和别的机型的代号会直接报错（如 `device=oneplus-8t` + `model=IN2010`）。

push 到 `main` 且改动 `boot/`、`config/`、`scripts/` 等目录时也会按 `all` 触发。

## boot 的来源

每个型号按顺序尝试：

1. **本地文件**：`boot/<代号>-boot.img`（`$GITHUB_WORKSPACE/boot`，命名见 `boot/README.md`）；
2. **远程链接**：该型号在 `config/devices/<机型>.json` 里的 `ota_url`，下载 OTA 后只提取
   `boot` 分区——A/B 包走 `payload.bin` + payload-dumper-go，A-only 包（9R ColorOS）直接
   从 zip 取 `boot.img`；
3. **都没有**：跳过该型号；全部型号都不可用时写 `boot-skipped.json`，只留内核产物。

单独提取或手工封装：

```sh
python3 scripts/ota.py --url <OTA链接> --partition boot --out .work/ota/manual
python3 scripts/pack_boot.py --image out/IN2020/Image --models IN2020
```

## 产物

Artifact `kernel-<代号列表>`，例如 `kernel-IN2010-IN2020`：

| 文件 | 说明 |
| --- | --- |
| `Image` | 编出来的 arm64 内核 |
| `kernel.config` | 最终 .config |
| `Module.symvers` / `System.map` | 导出符号 CRC、符号地址表 |
| `build.json` | 机型/系统、型号列表、源码分支与提交、补丁哈希、编译器、各类 SHA-256 |
| `<代号>-boot.img` | 每个型号一份可刷写的 boot |
| `boot-report.json` | 每个型号的 stock 来源、校验结果、输出 SHA-256 |
| `boot-skipped.json` | 跳过封装时记录原因 |

## 构建细节

- **工具链**：Ubuntu 22.04 runner 自带的 `clang-14` / `llvm-14` / `lld-14`；链接用
  `aarch64-linux-gnu-ld`，`CROSS_COMPILE_ARM32=arm-linux-gnueabi-`。
- **内核版本**：不动 `CONFIG_LOCALVERSION`，stock config 里是什么就是什么；原厂报
  `4.19.157-perf+`，其中 `+` 由 `scripts/setlocalversion` 在无 tag 的 git 树里补出，脚本
  只把源码目录初始化成无 tag 的 git 仓库来复现，构建后校验 release 与原厂登记值一致。
- **兼容处理**：vendor 目录覆盖、对应机型的 `vendor-oneplus-*.patch`、`compat-sm8250.patch`、
  `protoc-c` 还原 protobuf 布局、`certs/*.pem` 嵌入 `CONFIG_SYSTEM_TRUSTED_KEYS`。
- **移除 ReSukiSU**：脚本会断言最终 `.config` 里没有任何 `CONFIG_KSU*`。

## 本地复现

```sh
python3 scripts/plan.py --device oneplus-8t --model all          # 看会编几次
python3 scripts/build_kernel.py --device oneplus-8t --os oxygenos \
  --models KB2001,KB2003 --out out/KB2001-KB2003 --jobs "$(nproc)"
python3 scripts/pack_boot.py --image out/KB2001-KB2003/Image --models KB2001,KB2003

# 只取源码、打补丁、生成 .config 并校验 kernel release（不编译）
python3 scripts/build_kernel.py --device oneplus-9r --os coloros --prepare-only
```

需要 Linux + clang 14（Ubuntu 22.04 上 `apt install clang-14 llvm-14 lld-14`），
非 22.04 可设置 `CLANG_BIN_DIR=/path/to/llvm-14/bin`。

## 验证范围

- 4 个机型、9 个型号的 manifest / config SHA-256 / 模块证书 / compat schema 校验通过，
  `plan.py` 的合并结果（9 → 7）在本地验证过。
- 一加 8T / 9R 的 vendor 补丁与 `compat-sm8250.patch` 在各自固定提交上 `git apply --check` 通过。
- 一加 8 Pro 已本地完整编译（`4.19.157-perf+`、无 `CONFIG_KSU`、证书嵌入校验通过）；
  补丁的取舍也逐条验证过（见提交记录）。
- OTA 提取与 magiskboot 重打包已用合成镜像验证；未跑真实数 GB 的 OTA，也未真机验证。

## 已知限制

- 只替换 `boot.img` 的 kernel，ramdisk / dtb / header 沿用原厂；不对 AVB 重新签名，
  设备需要已解锁并禁用 vbmeta 校验。
- 不生成 `dtbo.img`，不处理 `vendor_boot.img`。
- boot 校验值以 `config/devices/*.json` 登记值为参考，不一致时默认只警告。
