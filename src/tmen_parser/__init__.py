# -*- coding: utf-8 -*-
"""tmen-parser：解析成都泰盟 BL-420N 导出的 .tmen 数据文件。"""
from .core import Channel, Event, TMENFile, detect_sampling_rate, parse_tmen

__version__ = "0.1.0"
__all__ = ["Channel", "Event", "TMENFile", "detect_sampling_rate", "parse_tmen", "__version__"]
