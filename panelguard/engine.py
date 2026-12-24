"""PanelGuard 可插拔能力底座。

所有「开源硬件复刻体检」能力都以 Check 插件形式挂载；新增能力只需继承 BaseCheck
并注册，无需改动解析核心或引擎。这让本工具是一个可持续生长的底座，而非单点检测器。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Type

from .model import Project


@dataclass
class Issue:
    severity: str          # error / warning / info
    code: str
    message: str
    detail: Dict = field(default_factory=dict)


@dataclass
class CheckResult:
    name: str
    passed: bool
    issues: List[Issue] = field(default_factory=list)
    metrics: Dict = field(default_factory=dict)
    artifacts: Dict[str, str] = field(default_factory=dict)  # 生成的文件名 -> 内容


class BaseCheck:
    name: str = "base"
    description: str = ""

    def run(self, project: Project, **kwargs) -> CheckResult:  # pragma: no cover
        raise NotImplementedError


class Engine:
    def __init__(self) -> None:
        self._checks: Dict[str, BaseCheck] = {}

    def register(self, check_cls: Type[BaseCheck]) -> "Engine":
        inst = check_cls()
        self._checks[inst.name] = inst
        return self

    @property
    def checks(self) -> Dict[str, BaseCheck]:
        return dict(self._checks)

    def run(self, project: Project, only: Optional[List[str]] = None, **kwargs) -> Dict[str, CheckResult]:
        names = only or list(self._checks.keys())
        unknown = [n for n in names if n not in self._checks]
        if unknown:
            raise ValueError(f"未知能力：{', '.join(unknown)}；可用能力：{', '.join(self._checks)}")
        results: Dict[str, CheckResult] = {}
        for n in names:
            if n not in self._checks:
                continue
            chk = self._checks[n]
            if n == "replication_report":
                results[n] = chk.run(project, results=results, **kwargs)
            else:
                results[n] = chk.run(project, **kwargs)
        return results

    @staticmethod
    def summary(results: Dict[str, CheckResult]) -> Dict:
        all_issues = [i for r in results.values() for i in r.issues]
        rep = results.get("replication_report")
        return {
            "checks": len(results),
            "passed": sum(1 for r in results.values() if r.passed),
            "errors": sum(1 for i in all_issues if i.severity == "error"),
            "warnings": sum(1 for i in all_issues if i.severity == "warning"),
            "replication_score": rep.metrics["replication_score"] if rep else None,
            "level": rep.metrics["level"] if rep else None,
        }
