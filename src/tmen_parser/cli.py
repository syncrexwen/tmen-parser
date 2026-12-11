# -*- coding: utf-8 -*-
"""命令行入口：解析 .tmen 文件并导出 CSV / 元信息。"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np

from .core import TMENFile, parse_tmen


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="tmen-parser",
        description="解析成都泰盟 BL-420N 导出的 .tmen 数据文件（OLE2/CFB 容器），"
                    "提取波形数据与采集元信息。",
    )
    p.add_argument("input", help="输入的 .tmen 文件路径")
    p.add_argument("-o", "--output", help="输出 CSV 路径（默认与输入同名、后缀 .csv）")
    p.add_argument("--fs", type=float, default=None,
                   help="采样率（Hz）。缺省时自动从 Config 流识别")
    p.add_argument("--info", action="store_true", help="仅打印元信息，不导出 CSV")
    p.add_argument("--json", metavar="PATH", help="将元信息另存为 JSON 文件")
    return p


def _default_output(input_path: str) -> str:
    base, _ = os.path.splitext(input_path)
    return base + ".csv"


def _sanitize_column(name: str, unit: str) -> str:
    col = (name or "channel").strip()
    if unit:
        col = f"{col}_{unit}"
    # CSV 表头去掉可能引起歧义的字符
    return col.replace(",", "_").replace(" ", "_").replace("[", "_").replace("]", "")


def _write_csv(tmen: TMENFile, output: str) -> None:
    n = tmen.sample_count
    t = np.arange(n, dtype=np.float64) / tmen.sampling_rate if tmen.sampling_rate else np.zeros(n)

    header = ["sample_index", "time_s"]
    for ch in tmen.channels:
        header.append(_sanitize_column(ch.name, ch.unit))

    cols = [np.arange(n, dtype=np.int64), t]
    for ch in tmen.channels:
        cols.append(ch.samples)

    data = np.column_stack(cols)
    np.savetxt(output, data, delimiter=",", header=",".join(header), comments="",
               fmt=["%d", "%.4f"] + ["%.7g"] * len(tmen.channels))
    print(f"已导出 CSV：{output}（{n} 行）")


def _print_info(tmen: TMENFile) -> None:
    print("=== .tmen 文件信息 ===")
    print(f"文件：{tmen.path}")
    print(f"设备：{tmen.device or '未知'}  序列号：{tmen.serial or '未知'}")
    print(f"采样率：{tmen.sampling_rate:.6g} Hz  （采样间隔 {tmen.sample_interval:.6g} s）")
    print(f"采样点数：{tmen.sample_count}  时长：{tmen.duration:.3f} s（{tmen.duration/60:.2f} min）")
    for ch in tmen.channels:
        print(f"通道 {ch.index}：名称={ch.name or '?'}  单位={ch.unit or '?'}  "
              f"点数={ch.sample_count}  范围=[{ch.min:.4g}, {ch.max:.4g}]")
    if tmen.events:
        print(f"事件标记（{len(tmen.events)} 条）：")
        for ev in tmen.events:
            ts = ev.time(tmen.sampling_rate)
            print(f"  #{ev.sample_index:>8d}  {ts:9.2f}s（{ts/60:6.2f} min）  {ev.tag}")
    if tmen.stimulation:
        st = tmen.stimulation
        t0 = st["start_sample"] / tmen.sampling_rate
        t1 = st["end_sample"] / tmen.sampling_rate
        freq = tmen.sampling_rate / st["mean_interval_samples"] if st["mean_interval_samples"] else 0.0
        print(f"电刺激：{st['pulse_count']} 个脉冲，起 {t0:.2f}s 止 {t1:.2f}s，"
              f"平均频率 {freq:.1f} Hz，参数 {[f'{p:.4g}' for p in st['parameters']]}")


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if not os.path.isfile(args.input):
        print(f"错误：文件不存在：{args.input}", file=sys.stderr)
        return 1

    try:
        tmen = parse_tmen(args.input, sampling_rate=args.fs)
    except Exception as exc:  # noqa: BLE001
        print(f"解析失败：{exc}", file=sys.stderr)
        return 1

    if not tmen.sampling_rate:
        print("警告：未能自动识别采样率，请用 --fs 显式指定（例如 --fs 200）。", file=sys.stderr)

    _print_info(tmen)

    if args.json:
        meta = {
            "file": tmen.path,
            "device": tmen.device,
            "serial": tmen.serial,
            "sampling_rate_hz": tmen.sampling_rate,
            "sample_count": tmen.sample_count,
            "duration_s": tmen.duration,
            "channels": [
                {"index": ch.index, "name": ch.name, "unit": ch.unit,
                 "sample_count": ch.sample_count, "min": ch.min, "max": ch.max}
                for ch in tmen.channels
            ],
            "events": [
                {"sample_index": ev.sample_index, "tag": ev.tag,
                 "time_s": ev.time(tmen.sampling_rate)}
                for ev in tmen.events
            ],
            "stimulation": tmen.stimulation,
        }
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        print(f"已保存元信息 JSON：{args.json}")

    if not args.info:
        _write_csv(tmen, args.output or _default_output(args.input))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
