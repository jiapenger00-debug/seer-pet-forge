"""Seer Pet Forge — 赛尔号精灵 → Hermes 桌宠，端到端。

输入名字或 id，产出 9 行图集 + pet.json + 预览 + 验收报告，并可安装激活。
"""
from . import (analyze, build, config, extract, fx, install, pipeline, plan,
               preview, resolve, sources, swf, verify)

__all__ = ["analyze", "build", "config", "extract", "fx", "install", "pipeline",
           "plan", "preview", "resolve", "sources", "swf", "verify"]
__version__ = "0.1.0"
