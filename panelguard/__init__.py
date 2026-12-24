"""PanelGuard — 多板制造一致性引擎。

从嘉立创 EDA .eprj3 真实工程出发，检测并修复多板混拼/量产交付的一致性痛点，
以可插拔能力底座支撑横向扩展。
"""
from .engine import Engine
from .eprj3 import build_project, load_eprj3, parse_source
from .checks.refdes import RefdesRemapCheck
from .checks.bom import BomMergeCheck
from .checks.ratlines import RatlineDenoiseCheck
from .checks.diffpair import DiffPlaneCheck
from .checks.preflight import PreflightCheck

__version__ = "0.2.0"


def default_engine() -> Engine:
    """装配全部内置能力的默认引擎。"""
    return (Engine()
            .register(RefdesRemapCheck)
            .register(BomMergeCheck)
            .register(RatlineDenoiseCheck)
            .register(DiffPlaneCheck)
            .register(PreflightCheck))


__all__ = [
    "Engine", "default_engine", "build_project", "load_eprj3", "parse_source",
    "RefdesRemapCheck", "BomMergeCheck", "RatlineDenoiseCheck", "DiffPlaneCheck", "PreflightCheck",
    "__version__",
]
