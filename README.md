# tmen-parser

解析成都泰盟（Chengdu Techman）**BL-420N 生物信号采集系统**导出的 `.tmen` 数据文件，提取其中的波形数据与采集元信息（采样率、通道名、单位、设备型号等），并导出为 CSV / JSON。

本仓库仅经过单个实验的tmen数据验证，不一定对所有.tmen数据都适用。

## 环境与安装

本仓库使用 **mise** 管理 Python 版本、**uv** 管理依赖。

| 工具 | 版本要求     |
| ---- | ------------ |
| mise | 任意近期版本 |
| uv   | 任意近期版本 |

```bash
# 1. 进入项目目录后，用 mise 安装指定 Python 版本（读取 mise.toml / .python-version）
mise install

# 2. 用 uv 创建虚拟环境并安装依赖（读取 pyproject.toml）
uv sync
```

依赖（见 `pyproject.toml`）：

- [`olefile`](https://pypi.org/project/olefile/) —— 读取 OLE2/CFB 复合文档容器；
- [`numpy`](https://pypi.org/project/numpy/) —— 高效解包 float32 波形数据。

> 说明：`.tmen` 本质上是一个微软 OLE2 复合文档（CFB，`D0 CF 11 E0 A1 B1 1A E1` 魔数），因此必须借助 `olefile` 这类能读取复合文档容器的库，而无法直接按普通二进制文件读取。

## 快速使用

```bash
# 解析并导出 CSV（默认输出到与输入同名的 .csv）
uv run tmen-parser example.tmen

# 只打印元信息，不导出 CSV
uv run tmen-parser example.tmen --info

# 指定输出路径、显式采样率、并额外导出元信息 JSON
uv run tmen-parser example.tmen -o out.csv --fs 200 --json meta.json
```

也可以使用模块方式调用（等价）：

```bash
uv run python -m tmen_parser example.tmen --info
```

### 命令行参数

| 参数           | 说明                                       |
| -------------- | ------------------------------------------ |
| `input`        | 输入的 `.tmen` 文件路径（必填）            |
| `-o, --output` | 输出 CSV 路径，默认与输入同名、后缀 `.csv` |
| `--fs`         | 采样率（Hz）。缺省时从 `Config` 流自动识别 |
| `--info`       | 只打印元信息，不导出 CSV                   |
| `--json PATH`  | 将元信息另存为 JSON 文件                   |

### 输出说明

**CSV** 每行一个采样点，列依次为：

```
sample_index,time_s,<通道名>_<单位>
```

- `sample_index`：采样点序号（从 0 开始）；
- `time_s`：相对采样起点的时间（秒，由 `sample_index / 采样率` 计算）；
- 后续每列对应一个通道，列名为“通道名_单位”（如 `PRESSURE_mmHg`）。

示例：

```text
sample_index,time_s,PRESSURE_mmHg
0,0.0000,63.12923
1,0.0050,85.37348
2,0.0100,100.1031
...
```

**JSON** 元信息包含：设备型号、序列号、采样率、采样点数、时长、各通道的名称/单位/点数/数值范围，以及事件标记（标签 + 采样点序号 + 时间）和电刺激信息（脉冲数、起止时间、平均频率、参数）。

## 文件格式解析说明

经逆向分析，`.tmen` 文件为 OLE2/CFB 复合文档，主要包含以下流（stream）：

| 流名                                           | 内容                                                 |
| ---------------------------------------------- | ---------------------------------------------------- |
| `Channel_DataN`                                | 第 N 通道的波形原始数据，按**小端 float32** 顺序存储 |
| `Config`                                       | 采集配置：采样率、通道名、单位、标定等               |
| `Index`                                        | 设备型号（`BL-420N`）、序列号等元信息                |
| `Event`                                        | 事件标记：实验者打的标签（UTF-16LE）及采样点序号     |
| `Stimulate`                                    | 电刺激记录：刺激脉冲序列（强度、起止时间、频率等）   |
| `Analysis` / `Measure`                         | 分析/测量相关，通常为空或极少内容                   |

核心解析逻辑：

1. 用 `olefile` 打开容器；
2. 遍历 `Channel_DataN` 流，按 `<f4`（小端 float32）解包为波形数组；
3. 从 `Config` 流中识别采样率、通道名与单位；
4. 从 `Index` 流中提取设备型号与序列号。

### 采样率的自动识别

`Config` 流中的字段**并非按 4 字节对齐**，因此采样率识别采用如下启发式策略（见 `core.detect_sampling_rate`）：

- 以 2 字节为步长扫描 `Config` 流，寻找“几乎为整数”的 float32 值；
- 该整数须属于常见标准采样率集合（`STANDARD_RATES`），且 ≥ 5 Hz；
- 取其中**最早出现**的值作为采样率。

该识别为**尽力而为**，在结构不同的文件中可能失准。若自动识别结果不正确，请用 `--fs` 显式指定采样率。

## 目录结构

```text
tmen-parser/
├── mise.toml            # mise 配置：Python 3.12
├── .python-version      # Python 版本
├── pyproject.toml       # uv 项目配置与依赖
├── README.md            # 本文档
├── .gitignore
├── src/
│   └── tmen_parser/
│       ├── __init__.py  # 公开 API（parse_tmen / TMENFile / Channel）
│       ├── core.py      # 解析核心
│       ├── cli.py       # 命令行入口
│       └── __main__.py  # 支持 python -m tmen_parser
└── tests/
    └── test_parse.py    # 基本回归测试
```

## 作为库使用

```python
from tmen_parser import parse_tmen

t = parse_tmen("example.tmen")
print(t.device, t.serial, t.sampling_rate)   # BL-420N 000000003505 200.0
print(t.sample_count, t.duration)            # 229408 1147.04
ch = t.channels[0]
print(ch.name, ch.unit, ch.samples[:5])      # PRESSURE mmHg [63.13 85.37 ...]
```

## 运行测试

```bash
uv run python -m unittest discover -s tests -v
```

可以使用环境变量 `TMEN_TEST_FILE` 指定测试文件路径；找不到数据时自动跳过，不算失败。

## 已知限制

- 采样率自动识别为启发式，非对齐/结构不同的文件可能误判，建议用 `--fs` 显式指定；
- 通道名/单位的识别同样为启发式，复杂的多通道配置建议人工核对；
- 事件标记解析依赖固定的记录标记字节，若不同固件/版本结构变化可能失效；
- 已在本实验室两批数据上验证：单通道血压（200 Hz）与双通道血压+呼吸（100 Hz，含事件标记）；其他通道类型（如整型）未覆盖；
- 记录起止的绝对时间戳未解析（仅根据采样点数与采样率推算时长）。
