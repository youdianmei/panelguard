"""PanelGuard — 开源硬件复刻体检引擎。

以嘉立创 EDA 真实 .eprj3 工程（索引 + pcb/*.epcb2 + sch/*/*.esch2）为输入，
在复刻者下单前完成 BOM 可采购性、SCH↔PCB 一致性、网络完整性、制造参数提取
与可复刻性评分。可插拔能力底座，新增能力无需改动解析核心。
"""
from .engine import Engine
from .eprj3 import build_project, load_eprj3, load_index, load_project, parse_source
from .checks.replication import (
    BomReadinessCheck, SchPcbConsistencyCheck, NetIntegrityCheck,
    FabricationProfileCheck, ReplicationReportCheck, REPLICATION_CHECKS,
)

__version__ = "0.3.0"


def default_engine() -> Engine:
    """装配全部内置能力的默认引擎。"""
    return (Engine()
            .register(BomReadinessCheck)
            .register(SchPcbConsistencyCheck)
            .register(NetIntegrityCheck)
            .register(FabricationProfileCheck)
            .register(ReplicationReportCheck))


__all__ = [
    "Engine", "default_engine", "build_project", "load_eprj3", "load_index", "load_project",
    "parse_source", "BomReadinessCheck", "SchPcbConsistencyCheck", "NetIntegrityCheck",
    "FabricationProfileCheck", "ReplicationReportCheck", "REPLICATION_CHECKS", "__version__",
]
