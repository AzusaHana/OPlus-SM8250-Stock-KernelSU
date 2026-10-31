# oplus-sm8250 内核编译工作流（不含 ReSukiSU）

用 GitHub Actions 从 OnePlusOSS 官方源码编译一加 8 / 8 Pro / 8T / 9R（SM8250，
Linux 4.19.157）的内核，并把编出来的 `Image` 换进原厂 `boot.img`。

**仓库里不存内核源码**：源码在编译时按 `config/devices/<机型>.json` 里固定的
仓库 / 分支 / 提交远程获取（codeload tarball，不进 git 历史）。

**内核里没有任何 ReSukiSU / KernelSU 代码**：没有 `drivers/kernelsu`、没有 `CONFIG_KSU*`、
没有 execve/faccessat/stat/reboot 钩子补丁。原厂的模块签名强制校验、protobuf 网络协议
布局和导出符号 CRC 都按原样保留，所以替换内核后原有 vendor 模块还能加载。

## 支持的机型

| 机型 | codename | 内核分支 / 提交 | ColorOS | OxygenOS |
| --- | --- | --- | --- | --- |
| 一加 8 | instantnoodle | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2010 · 13.1.0.190(CN01) | IN2013 · 13.1.0.593(EX01) |
| 一加 8 Pro | instantnoodlep | `oneplus/sm8250_t_13.1_op8` / `1d2678a3` | IN2020 · 13.1.0.190(CN01) | IN2023 · 13.1.0.591(EX01) |
| 一加 8T | kebab | `oneplus/sm8250_u_14.0.0_op8t` / `846e71f2` | KB2000 · 14.0.0.602(CN01) | KB2001 · 14.0.0.1311(EX01) · KB2003 |
| 一加 9R | lemonades | `oneplus/sm8250_u_14.0.0_op9r` / `b339700f` | LE2100 · 14.0.0.605(CN01)（A-only） | LE2101 · 14.0.0.2401(EX01)（A/B） |

每个机型的内核仓库、vendor 仓库、提交、stock config、原厂模块证书、compat protobuf
schema 和 boot 校验值都在 `config/devices/*.json` 里，单独一个文件，互不影响。

```
.github/workflows/build.yml     机型 × 系统 矩阵：编译 → 封装 boot → 上传产物
scripts/build_kernel.py         编译内核（远程取源码、打补丁、make Image）
scripts/pack_boot.py            按型号选 boot（本地优先/远程 OTA）并用 magiskboot 重打包
scripts/ota.py                  从 OTA 提取单一分区（payload-dumper-go，支持 A-only 直取）
scripts/common.py               下载、解包、打补丁等公共函数
scripts/trust.py                原厂模块签名证书信任（只保留，不放宽）
scripts/protocol.py             还原原厂 netlink protobuf 布局（genksyms ABI）
config/devices/*.json           机型清单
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
| `os` | `all` / `coloros` / `oxygenos` | `all` |
| `models` | 只封装指定型号，逗号分隔（如 `KB2003`） | 空 = 全部 |
| `skip_boot` | 只编译内核 | `false` |
| `strict_boot` | boot.img 与原厂登记校验值不一致时直接失败 | `false` |

`all` × `all` 会展开成 8 个并行 job（每个机型/系统一个 runner）。push 到 `main`
且改到 `boot/`、`config/`、`scripts/`、`patches/` 等目录时也会触发。

## boot 的来源

对每个型号依次尝试：

1. **本地文件**：`boot/<型号>-boot.img`（`$GITHUB_WORKSPACE/boot`，命名见 `boot/README.md`）；
2. **远程链接**：`config/devices/<机型>.json` 中该型号的 `ota_url`，下载 OTA 后只提取
   `boot` 分区——A/B 包走 `payload.bin` + payload-dumper-go，A-only 包（9R ColorOS）
   直接从 zip 取 `boot.img`；
3. **都没有**：该型号跳过；所有型号都不可用时写 `boot-skipped.json`，只上传内核产物。

可以在 `config/devices/*.json` 里改 `ota_url`，或在本地用
`python3 scripts/pack_boot.py --device oneplus-8t --os oxygenos --url KB2003=<新链接>` 临时替换。

单独提取某个分区：

```sh
python3 scripts/ota.py --url <OTA链接> --partition boot --out .work/ota/manual
```

## 产物

Artifact `<机型>-<系统>`：

| 文件 | 说明 |
| --- | --- |
| `Image` | arm64 内核（未压缩） |
| `kernel.config` | 最终生效的 .config |
| `Module.symvers` | 导出符号 + CRC |
| `System.map` | 符号地址表 |
| `build.json` | 源码分支/提交、补丁哈希、编译器、release、各类 SHA-256 |
| `<型号>-boot.img` | 用原厂 boot 封装好的可刷写镜像 |
| `boot-report.json` | 每个型号的 stock 来源、校验结果、输出镜像 SHA-256 |
| `boot-skipped.json` | 跳过封装时记录原因 |

## 构建细节

- **工具链**：Ubuntu 22.04 runner 自带的 `clang-14` / `llvm-14` / `lld-14`，与参考项目
  一致；链接用 `aarch64-linux-gnu-ld`，`CROSS_COMPILE_ARM32=arm-linux-gnueabi-`。
- **内核版本**：不动 `CONFIG_LOCALVERSION`，stock config 里是什么就是什么。原厂镜像
  报 `4.19.157-perf+`，其中 `+` 是 `scripts/setlocalversion` 在"无 tag 的 git 树"里
  补的，所以脚本只把源码目录初始化成无 tag 的 git 仓库来复现这个字符，不新增也不修改
  任何版本配置；构建结束会校验 `kernel.release` 与原厂登记值一致。
- **与原厂一致的兼容处理**：vendor 目录覆盖、对应机型的 `vendor-oneplus-*.patch`、
  `compat-sm8250.patch`、`protoc-c` 还原 netlink protobuf 布局、`certs/*.pem` 嵌入
  `CONFIG_SYSTEM_TRUSTED_KEYS`（`CONFIG_MODULE_SIG_FORCE=y` 保持不变）。
- **移除 ReSukiSU**：脚本会断言最终 `.config` 里没有任何 `CONFIG_KSU*`。

## 本地复现

```sh
python3 scripts/build_kernel.py --device oneplus-8t --os oxygenos --jobs "$(nproc)"
python3 scripts/pack_boot.py --device oneplus-8t --os oxygenos

# 只取源码、打补丁、生成 .config 并校验 kernel release（不编译，几分钟）
python3 scripts/build_kernel.py --device oneplus-9r --os coloros --prepare-only
```

需要 Linux + clang 14（Ubuntu 22.04 上 `apt install clang-14 llvm-14 lld-14`），
非 22.04 可设置 `CLANG_BIN_DIR=/path/to/llvm-14/bin`。

## 验证范围

- 4 个机型的 manifest、stock config SHA-256、原厂模块证书、compat protobuf schema 全部校验通过。
- 一加 8T / 9R 的 `vendor-oneplus-*.patch` 与 `compat-sm8250.patch` 在各自固定提交上
  `git apply --check` 通过，`oplus_native_features.mk` 与 `vendor/kona-perf_defconfig` 均存在。
- 一加 8 Pro 已本地完整编译验证（`4.19.157-perf+`、无 `CONFIG_KSU`、证书嵌入校验通过）；
  一加 8 与其同一内核提交，8T / 9R 未做本地完整编译。
- OTA 提取与 magiskboot 重打包流程已用合成镜像验证；未跑真实数 GB 的 OTA，也未真机验证。

## 已知限制

- 只替换 `boot.img` 的 kernel，ramdisk / dtb / header 沿用原厂；不对 AVB 重新签名，
  设备需要已解锁并禁用 vbmeta 校验。
- 不生成 `dtbo.img`，不处理 `vendor_boot.img`。
- 未做真机验证；boot 校验值以 `config/devices/*.json` 登记值为参考，不一致时默认只警告，
  需要强制则用 `strict_boot`。
- 一次全量（8 个 job）会下载多份 OTA（每份数 GB），按需用 `device` / `os` / `models` 收窄。
