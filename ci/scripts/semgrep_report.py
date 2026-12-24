#!/usr/bin/env python3
"""Print and export strictly safe location fields from Semgrep SARIF reports."""

import json
import sys
from pathlib import Path

LIMIT = 100
OUTPUT = Path("semgrep-findings.json")


def _escaped(value: object) -> str:
    return json.dumps(str(value), ensure_ascii=True)[1:-1]


def main(paths: list[str]) -> int:
    """Parse SARIF files in `paths`, print safe summaries, and write `semgrep-findings.json`."""
    findings: list[dict[str, object]] = []
    for name in paths:
        path = Path(name)
        if not path.is_file():
            continue
        report = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(report, dict):
            msg = f"{path}: expected a SARIF JSON object"
            raise ValueError(msg)
        for run in report.get("runs", []):
            if not isinstance(run, dict):
                continue
            for result in run.get("results", []):
                if not isinstance(result, dict):
                    continue
                locations = result.get("locations") or []
                first_loc = next((item for item in locations if isinstance(item, dict)), {})
                physical = first_loc.get("physicalLocation")
                physical_map = physical if isinstance(physical, dict) else {}
                artifact = physical_map.get("artifactLocation")
                artifact_map = artifact if isinstance(artifact, dict) else {}
                region = physical_map.get("region")
                region_map = region if isinstance(region, dict) else {}
                findings.append(
                    {
                        "rule_id": result.get("ruleId", ""),
                        "file": artifact_map.get("uri", ""),
                        "start_line": region_map.get("startLine", ""),
                        "severity": result.get("level", ""),
                    }
                )

    OUTPUT.write_text(json.dumps(findings[:LIMIT], ensure_ascii=True) + "\n", encoding="utf-8")
    for finding in findings[:LIMIT]:
        print(
            f"RuleID={_escaped(finding['rule_id'])} "
            f"File={_escaped(finding['file'])} "
            f"StartLine={_escaped(finding['start_line'])} "
            f"Severity={_escaped(finding['severity'])}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
