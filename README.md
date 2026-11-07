# oplus-sm8250 内核构建

用 GitHub Actions 从 OnePlusOSS 官方源码编译一加 8 / 8 Pro / 8T / 9R（SM8250，
Linux 4.19.157）内核，并把编译出来的 `Image` 换进原厂 `boot.img`。

- 仓库里不存内核源码、也不缓存：每次构建按 `config/devices/<机型>.json` 里固定的
  仓库 / 分支 / 提交现场拉取。
- 内核 release、模块签名证书、protobuf 布局、导出符号 CRC 均与原厂保持一致。

## 机型与代号

代号本身决定 ColorOS / OxygenOS：

| 机型 | codename | 内核分支 / 提交 | ColorOS | OxygenOS |
| --- | --- | --- | --- | --- |
| 一加 8 | instantnoodle | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2010 | IN2013 |
| 一加 8 Pro | instantnoodlep | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2020 | IN2023 |
| 一加 8T | kebab | `oneplus/sm8250_u_14.0.0_op8t` / `846e71f2` | KB2000 | KB2001 / KB2003 |
| 一加 9R | lemonades | `oneplus/sm8250_u_14.0.0_op9r` / `b339700f` | LE2100（A-only） | LE2101（A/B） |

## 相同内核的型号合并编译

一次编译的身份 = **内核提交 + vendor 提交 + stock config + 模块签名证书 + 补丁**
（`scripts/catalog.py: kernel_key`）。全同则只编一次，剩下的差别只是封装哪份原厂 boot。

| 编译 | 型号 | 机型 / 系统 |
| --- | --- | --- |
| 1 | IN2010 + IN2020 | 一加 8 / 8 Pro ColorOS |
| 2 | IN2013 | 一加 8 OxygenOS |
| 3 | IN2023 | 一加 8 Pro OxygenOS |
| 4 | KB2000 | 一加 8T ColorOS |
| 5 | KB2001 + KB2003 | 一加 8T OxygenOS |
| 6 | LE2100 | 一加 9R ColorOS |
| 7 | LE2101 | 一加 9R OxygenOS |

内核只编 7 次，但 **9 个型号各自封装、各自上传**自己的 `boot.img`：内核相同不代表 boot
相同（`boot-<代号>` 与 `kernel-<代号列表>` 是两套产物）。

> 证书也算身份：`CONFIG_MODULE_SIG_FORCE=y` 下，不同系统/机型的内核嵌的模块签名证书
> 不同，Image 就不同；只按分支或 config 合并会让其中一个拿到错证书，原厂 vendor 模块
> 会全部加载失败。

## 目录

```
.github/workflows/build.yml     手动触发 -> 构建矩阵 -> 编译 -> 封装 boot -> 上传
scripts/plan.py                 把选中的型号按内核身份合并成矩阵
scripts/catalog.py              型号 -> 机型/系统/变体，kernel_key 计算
scripts/build_kernel.py         编译内核（远程取源码、打补丁、make Image）
scripts/pack_boot.py            用同一份 Image 给每个型号封装 boot.img
scripts/ota.py                  OTA 取单一分区（远程 range 读取，不下载整包）
scripts/common.py               下载、解包、打补丁等公共函数
scripts/trust.py                原厂模块签名证书信任
scripts/protocol.py             还原原厂 netlink protobuf 布局
config/devices/*.json           机型清单（源码提交、config、证书、型号与 OTA）
config/stock/<机型>/*.config    从原厂 boot 提取的 .config
config/extra.config             在 stock config 之后追加的少量 Kconfig
certs/<机型>/*.pem              原厂模块签名证书
compat/sm8250/<family>/         原厂 protobuf 描述与反射元数据
patches/                        vendor 补丁（三份）+ SM8250 兼容补丁
boot/                           放 <代号>-boot.img（见 boot/README.md）
```

## 使用

只有两个输入，且**只在手动触发时运行**：

| 输入 | 说明 | 默认 |
| --- | --- | --- |
| `model` | `all` 或具体代号（`IN2010`、`KB2003`…），代号决定机型与 ColorOS/OxygenOS | `all` |
| `kernelsu` | 是否集成 KernelSU（见下文） | `false` |

- `all`：9 个型号 → 7 个内核 job + 9 个 boot job。
- 只选一个代号（例如 `IN2023`）：只跑 1 个内核 job + 1 个 boot job。

## 流程

1. `prepare`：把选中的型号按内核身份合并成 7 次编译，同时为每个型号生成一条封装任务；
2. `kernel`：每个身份编一次 `Image`，上传 `kernel-<代号列表>`；
3. `boot`：**每个型号一个 job**，下载对应内核产物，用自己的 stock boot 封装，上传
   `boot-<代号>`。

一加 8 与 8 Pro 的 ColorOS 内核完全一样，但 workflow 仍会分别跑 `boot-IN2010` 和
`boot-IN2020` 两个 job，各自从自己的固件取 boot，不会互相复用。勾选 `kernelsu` 时，
内核产物和 boot 文件名都会带 `-KSU` 后缀，不会和原版产物混在一起。

## KernelSU（可选）

勾选 `kernelsu` 后，`build_kernel.py` 在拉取内核源码之后执行官方安装脚本：

```sh
curl -LSs https://raw.githubusercontent.com/backslashxx/KernelSU/master/kernel/setup.sh | bash -s master
```

脚本会把 `backslashxx/KernelSU` 克隆到内核树里、建好 `drivers/kernelsu` 符号链接，并在
`drivers/Makefile` / `drivers/Kconfig` 里加条目。

配置上只需要显式打开分支链接钩子，其余选项（`CONFIG_KSU`、`KSU_LSM_SECURITY_HOOKS`、
`KSU_FEATURE_SULOG`、`KSU_FEATURE_ADBROOT`、`KSU_HEURISTIC_IN_TREE_BUILD`）在 Kconfig 里
默认就是 `y`，不用手写：

```
CONFIG_KSU_HACK_ARM64_BRANCH_LINK=y
```

构建完成后 `build.json` 会记录 KernelSU 的提交、安装脚本和生效的 `CONFIG_KSU*` 选项，
工作流摘要里会多出一段 **KernelSU** 汇总。

## boot 的来源

每个型号按顺序尝试：

1. **本地文件**：`boot/<代号>-boot.img`（命名见 `boot/README.md`）；
2. **远程链接**：该型号在 `config/devices/<机型>.json` 里的 `ota_url`，用
   [payload_dumper](https://github.com/5ec1cff/payload-dumper) 通过 HTTP range 请求
   直接读 OTA 里的 `payload.bin`，**不下载整包**；A-only 包（9R ColorOS）里 `boot.img`
   是直接存放的，同样用 range 请求从 zip 里取出；
3. **都没有**：跳过该型号；全部型号都不可用时写 `boot-skipped.json`。

封装时会把 boot cmdline 里的 `androidboot.vbmeta.device_state` 强制设为 `unlocked`
（原来的值会替换掉）。不写这一项的话，刷进去之后指纹 HAL 不工作——指纹会不可用。

```sh
# 单独取一个分区（本地或远程都行）
python3 scripts/ota.py --url <OTA链接> --partition boot --out .work/ota/manual
python3 scripts/pack_boot.py --image out/IN2020/Image --models IN2020
```

本地运行提取需要装一次：

```sh
pip install git+https://github.com/5ec1cff/payload-dumper
```

## 产物

每个型号一份 boot 产物，内核产物单独上传：

**`kernel-<代号列表>`**（同一份 Image，例如 `kernel-IN2010-IN2020`）

| 文件 | 说明 |
| --- | --- |
| `Image` | 编出来的 arm64 内核 |
| `kernel.config` | 最终 .config |
| `Module.symvers` / `System.map` | 导出符号 CRC、符号地址表 |
| `build.json` | 机型/系统、型号列表、源码分支与提交、补丁哈希、编译器、各类 SHA-256 |

**`boot-<代号>`**（每个型号一份，例如 `boot-IN2020`）

| 文件 | 说明 |
| --- | --- |
| `<代号>-boot.img`（KSU 构建为 `<代号>-KSU-boot.img`） | 用该型号自己的原厂 boot 封装出来的可刷写镜像 |
| `boot-report.json` | stock 来源、校验结果、输出 SHA-256 |
| `boot-skipped.json` | 该型号没有可用 stock boot 时记录原因 |

## 构建细节

- **工具链**：Android NDK r25c 的 clang（14.0.7），下载后由 `actions/cache@v5` 缓存，
  不再安装系统 clang；binutils 用系统的 `aarch64-linux-gnu-ld` /
  `aarch64-linux-gnu-objcopy`，`CROSS_COMPILE_ARM32=arm-linux-gnueabi-`。
- **内核版本**：不动 `CONFIG_LOCALVERSION`，stock config 里是什么就是什么；原厂报
  `4.19.157-perf+`，其中 `+` 由 `scripts/setlocalversion` 在无 tag 的 git 树里补出，脚本
  只把源码目录初始化成无 tag 的 git 仓库来复现，构建后校验 release 与原厂登记值一致。
- **兼容处理**：vendor 目录覆盖、对应机型的 `vendor-oneplus-*.patch`、`compat-sm8250.patch`、
  `protoc-c` 还原 protobuf 布局、`certs/*.pem` 嵌入 `CONFIG_SYSTEM_TRUSTED_KEYS`。
- **KernelSU**：可选，见上文；启用时 `build.json` 的 `kernelsu` 字段记录仓库/提交/配置。

## 本地复现

```sh
python3 scripts/plan.py --device oneplus-8t --model all          # 看会编几次
python3 scripts/build_kernel.py --device oneplus-8t --os oxygenos \
  --models KB2001,KB2003 --out out/KB2001-KB2003 --jobs "$(nproc)"
python3 scripts/pack_boot.py --image out/KB2001-KB2003/Image --models KB2001,KB2003

# 只取源码、打补丁、生成 .config 并校验 kernel release（不编译）
python3 scripts/build_kernel.py --device oneplus-9r --os coloros --prepare-only
```

需要 Linux + clang 14（Ubuntu 22.04 上 `apt install clang-14 llvm-14 lld-14`）。
系统没有 clang-14 时可以用 LLVM 14.0.6 的独立 tarball，指向它的 bin 目录即可：

```sh
CLANG_BIN_DIR=/path/to/llvm-14.0.6-x86_64/bin \
  python3 scripts/build_kernel.py --device oneplus-8-pro --os coloros --jobs "$(nproc)"
```

> 已实测编过 IN2020 ColorOS（release `4.19.157-perf+`、Image 45,082,640 字节、
> 导出符号 CRC 三种工具链完全一致）：
> - ClangBuiltLinux clang 14.0.6 的官方 tarball；
> - Android NDK r25c 的 clang（14.0.7）：
>   `CLANG_BIN_DIR=/path/to/android-ndk-r25c/toolchains/llvm/prebuilt/linux-x86_64/bin`。

## 已知限制

- 只替换 `boot.img` 的 kernel，ramdisk / dtb / header 沿用原厂；不对 AVB 重新签名，
  设备需要已解锁并禁用 vbmeta 校验。
- 不生成 `dtbo.img`，不处理 `vendor_boot.img`。
- boot 校验值以 `config/devices/*.json` 登记值为参考，不一致时默认只警告。
- 未做真机验证；远程 OTA 提取依赖服务器支持 HTTP range 请求。
