# -*- coding: utf-8 -*-
"""成都泰盟 BL-420N ``.tmen`` 数据文件解析核心。

``.tmen`` 文件本质上是一个 OLE2/CFB（复合文档）容器，其中：

* ``Channel_DataN`` 流：第 N 通道的波形原始数据，按小端 float32 顺序存储；
* ``Config`` 流：采集配置（采样率、通道名、单位等）与通道标定信息；
* ``Index`` 流：设备型号、序列号等元信息。

本模块只依赖 ``olefile`` 读取复合文档容器，依赖 ``numpy`` 做高效解包。
"""
from __future__ import annotations

import math
import re
import struct
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import olefile

__all__ = ["Channel", "TMENFile", "parse_tmen", "detect_sampling_rate"]

# 常见的标准采样率（Hz），用于自动识别采样率字段
STANDARD_RATES = {
    1, 2, 5, 10, 20, 25, 50, 100, 125, 200, 250, 400, 500,
    1000, 2000, 2500, 5000, 10000, 20000, 50000, 100000,
}

# 常见单位，用于在 Config 流中识别“单位”字段
KNOWN_UNITS = {
    "mmHg", "kPa", "cmH2O", "mV", "uV", "μV", "V", "A", "mA",
    "μA", "%", "Hz", "kPa", "L/min", "ml/min", "mL/min",
    "L/M", "mL/M", "ml/M", "℃", "°C",
}

# 设备型号 / 序列号 / 通道名等可打印字符串的宽松匹配
_RE_WORD = re.compile(rb"[A-Za-z][A-Za-z0-9_%\-/]{1,31}")
_RE_DEVICE = re.compile(rb"BL-\d+[A-Z]?")
_RE_SERIAL = re.compile(rb"\d{6,20}")


@dataclass
class Channel:
    """单个采集通道。"""

    index: int
    name: str
    unit: str
    samples: np.ndarray = field(repr=False)

    @property
    def sample_count(self) -> int:
        return int(self.samples.size)

    @property
    def min(self) -> float:
        return float(np.nanmin(self.samples))

    @property
    def max(self) -> float:
        return float(np.nanmax(self.samples))


@dataclass
class Event:
    """一条事件标记（Event 流中的标签及其采样点序号）。"""

    sample_index: int
    tag: str

    def time(self, sampling_rate: float) -> float:
        return self.sample_index / sampling_rate if sampling_rate else 0.0


@dataclass
class TMENFile:
    """解析后的 ``.tmen`` 文件。"""

    path: str
    device: str
    serial: str
    sampling_rate: float
    channels: list[Channel] = field(default_factory=list)
    events: list[Event] = field(default_factory=list)
    stimulation: dict | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def sample_count(self) -> int:
        return self.channels[0].sample_count if self.channels else 0

    @property
    def duration(self) -> float:
        if not self.sampling_rate or not self.sample_count:
            return 0.0
        return self.sample_count / self.sampling_rate

    @property
    def sample_interval(self) -> float:
        return 1.0 / self.sampling_rate if self.sampling_rate else 0.0


def _read_stream(ole: olefile.OleFileIO, name: str) -> bytes:
    if not ole.exists(name):
        return b""
    return ole.openstream(name).read()


def _stream_names(ole: olefile.OleFileIO) -> list[str]:
    names = []
    for entry in ole.listdir():
        names.append("/".join(entry))
    return names


def _iter_strings(data: bytes, min_len: int = 2) -> list[bytes]:
    """提取以 NUL 分隔的可打印 ASCII 片段。"""
    out = []
    for m in re.finditer(rb"[ -~]{%d,}" % min_len, data):
        out.append(m.group(0))
    return out


def _extract_channels(ole: olefile.OleFileIO) -> list[Channel]:
    channels: list[Channel] = []
    for name in sorted(_stream_names(ole)):
        if not name.startswith("Channel_Data"):
            continue
        try:
            idx = int(name.split("Channel_Data")[1])
        except ValueError:
            continue
        raw = _read_stream(ole, name)
        if not raw:
            continue
        # float32 小端，字节数须为 4 的整数倍
        usable = len(raw) - (len(raw) % 4)
        samples = np.frombuffer(raw[:usable], dtype="<f4").astype(np.float32)
        channels.append(Channel(index=idx, name="", unit="", samples=samples))
    channels.sort(key=lambda c: c.index)
    return channels


def detect_sampling_rate(config: bytes) -> Optional[float]:
    """从 ``Config`` 流中自动识别采样率（Hz）。

    策略：以 2 字节为步长扫描 ``Config``，寻找“几乎为整数”的 float32 值，
    且该整数属于常见标准采样率集合；取其中**最早出现**的值。

    说明：BL-420N 的 ``Config`` 中字段并非按 4 字节对齐，因此按 2 字节步长
    扫描以覆盖两种可能的浮点对齐方式。该识别为尽力而为，可用 ``--fs`` 覆盖。
    """
    candidates: list[tuple[int, int]] = []
    for off in range(0, len(config) - 3, 2):
        v = struct.unpack_from("<f", config, off)[0]
        if not math.isfinite(v) or v <= 0:
            continue
        r = round(v)
        if abs(v - r) < 1e-3 and r in STANDARD_RATES and r >= 5:
            candidates.append((off, r))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return float(candidates[0][1])


def _extract_device_info(index_data: bytes, config_data: bytes) -> tuple[str, str]:
    device = ""
    serial = ""
    blob = index_data + config_data
    m = _RE_DEVICE.search(blob)
    if m:
        device = m.group(0).decode("ascii", "replace")
    s = _RE_SERIAL.search(index_data or config_data)
    if s:
        serial = s.group(0).decode("ascii", "replace")
    return device, serial


def _extract_channel_labels(config: bytes, n_channels: int) -> tuple[list[str], list[str]]:
    """尽力识别通道名与单位。

    通道名：Config 中出现的、由字母开头的标识符（排除已知单位）。
    单位：Config 中出现的已知单位字符串。
    """
    strings = _iter_strings(config)
    words: list[str] = []
    for s in strings:
        for w in _RE_WORD.findall(s):
            text = w.decode("ascii", "replace")
            if len(text) >= 2:
                words.append(text)

    units: list[str] = []
    names: list[str] = []
    seen = set()
    for w in words:
        if w in seen:
            continue
        seen.add(w)
        if w in KNOWN_UNITS or w.lower() in {u.lower() for u in KNOWN_UNITS}:
            units.append(w)
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,15}", w):
            names.append(w)

    # 与通道数对齐（缺省用 CH1/CH2 兜底）
    while len(names) < n_channels:
        names.append(f"CH{len(names) + 1}")
    while len(units) < n_channels:
        units.append("")
    return names[:n_channels], units[:n_channels]


def _parse_events(event_data: bytes) -> list[Event]:
    """从 ``Event`` 流中解析事件标记（按记录结构）。

    每条记录为固定结构：0x04 处的 int16 为“标签字节数 + 2”，0x10 处为样本序号
    （int32 小端），0x28 处起为 UTF-16LE 标签（NUL 结尾）。据此逐条推进解析。
    该解析为尽力而为；若结构不符则返回空列表。
    """
    events: list[Event] = []
    pos = 0
    while pos + 0x28 <= len(event_data):
        tag_len = struct.unpack_from("<H", event_data, pos + 4)[0] - 2
        if tag_len < 2 or tag_len > 64 or pos + 0x28 + tag_len > len(event_data):
            break
        sidx = struct.unpack_from("<i", event_data, pos + 0x10)[0]
        tag = event_data[pos + 0x28: pos + 0x28 + tag_len].decode("utf-16-le", "replace")
        if 0 <= sidx < 10**9 and tag.strip():
            events.append(Event(sample_index=sidx, tag=tag))
        pos += 0x28 + tag_len + 2
    return events


def _parse_stimulate(stim_data: bytes) -> dict | None:
    """从 ``Stimulate`` 流解析电刺激记录（尽力而为）。

    ``Stimulate`` 流为 44 字节的定长记录序列，每条记录 0x28 处为刺激脉冲的样本序号，
    0x10～0x27 为刺激参数（float32，其中首项通常为刺激强度）。据此统计脉冲次数、
    起止时间与平均频率。
    """
    BLK = 44
    if len(stim_data) < BLK or len(stim_data) % BLK != 0:
        return None
    n = len(stim_data) // BLK
    indices = [struct.unpack_from("<i", stim_data, i * BLK + 0x28)[0] for i in range(n)]
    params = [struct.unpack_from("<f", stim_data, 0x10 + o)[0] for o in (0, 4, 8, 12, 16, 20)]
    diffs = [indices[i + 1] - indices[i] for i in range(n - 1)]
    if not indices or min(indices) < 0:
        return None
    return {
        "pulse_count": n,
        "start_sample": min(indices),
        "end_sample": max(indices),
        "mean_interval_samples": (sum(diffs) / len(diffs)) if diffs else 0.0,
        "parameters": params,
    }


def parse_tmen(path: str, sampling_rate: Optional[float] = None) -> TMENFile:
    """解析 ``.tmen`` 文件。

    Parameters
    ----------
    path : str
        ``.tmen`` 文件路径。
    sampling_rate : float, optional
        采样率（Hz）。若为 ``None`` 则尝试从 ``Config`` 流自动识别。
    """
    ole = olefile.OleFileIO(path)
    try:
        config = _read_stream(ole, "Config")
        index = _read_stream(ole, "Index")
        event = _read_stream(ole, "Event")
        stimulate = _read_stream(ole, "Stimulate")

        channels = _extract_channels(ole)
        if not channels:
            raise ValueError("未在文件中找到任何 Channel_DataN 数据流")

        fs = sampling_rate or detect_sampling_rate(config)

        device, serial = _extract_device_info(index, config)
        names, units = _extract_channel_labels(config, len(channels))
        for ch, nm, un in zip(channels, names, units):
            ch.name = nm
            ch.unit = un

        events = _parse_events(event)
        stimulation = _parse_stimulate(stimulate)

        meta = {
            "streams": _stream_names(ole),
            "strings_in_config": [s.decode("ascii", "replace") for s in _iter_strings(config)],
            "sampling_rate_auto": fs if sampling_rate is None else None,
        }
        return TMENFile(
            path=path,
            device=device,
            serial=serial,
            sampling_rate=fs or 0.0,
            channels=channels,
            events=events,
            stimulation=stimulation,
            metadata=meta,
        )
    finally:
        ole.close()
