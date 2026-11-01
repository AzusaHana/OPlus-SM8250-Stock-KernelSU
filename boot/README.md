# boot/

把原厂 boot.img 放在这里，文件名必须是 **`<型号>-boot.img`**（大小写不敏感，扩展名 `.img`）。

| 机型 | 系统 | 型号 | 文件名 | 固件 |
| --- | --- | --- | --- | --- |
| 一加 8 | ColorOS | IN2010 | `IN2010-boot.img` | IN2010_13.1.0.190(CN01) |
| 一加 8 | OxygenOS | IN2013 | `IN2013-boot.img` | IN2013_13.1.0.593(EX01) |
| 一加 8 Pro | ColorOS | IN2020 | `IN2020-boot.img` | IN2020_13.1.0.190(CN01) |
| 一加 8 Pro | OxygenOS | IN2023 | `IN2023-boot.img` | IN2023_13.1.0.591(EX01) |
| 一加 8T | ColorOS | KB2000 | `KB2000-boot.img` | KB2000_14.0.0.602(CN01) |
| 一加 8T | OxygenOS | KB2001 | `KB2001-boot.img` | KB2001_14.0.0.1311(EX01) |
| 一加 8T | OxygenOS | KB2003 | `KB2003-boot.img` | 对应 KB2003 的 14.0.0.1311(EX01) |
| 一加 9R | ColorOS（A-only） | LE2100 | `LE2100-boot.img` | LE2100_14.0.0.605(CN01) |
| 一加 9R | OxygenOS（A/B） | LE2101 | `LE2101-boot.img` | LE2101_14.0.0.2401(EX01) |

规则：

- 同一个机型/系统可以同时放多个型号，工作流会为每个型号各封装一份 `<型号>-boot.img`。
- 原厂 boot 一般是 100,663,296 字节，SHA-256 登记在 `config/devices/*.json`；
  不一致时默认只警告。
- 这里只放 `boot.img`，不要放 `vendor_boot.img` / `dtbo.img`。
- 这些文件约 96 MB，默认被 `.gitignore` 忽略；要让 CI 用本地文件，需要
  `git add -f boot/IN2020-boot.img` 强制入库。
- 不放文件也可以：只要 `config/devices/*.json` 里该型号有 `ota_url`，工作流会用
  payload_dumper 通过 HTTP range 请求直接从链接里取 `boot` 分区，不下载整包
  （A-only 包则直接从 zip 里取 `boot.img`）。
