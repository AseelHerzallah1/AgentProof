"""Trusted HTTP checks. Mounted only into the verifier container, never the agent image."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request


def main(base_url: str, checks_path: str) -> int:
    checks = json.loads(open(checks_path, encoding="utf-8").read())
    failures: list[dict] = []
    for check in checks:
        url = base_url.rstrip("/") + check["path"]
        status = 0
        body = b""
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                status = int(response.status)
                body = response.read()
        except urllib.error.HTTPError as exc:
            status = int(exc.code)
            body = exc.read()
        except Exception as exc:  # noqa: BLE001 — surface probe errors to the verifier
            failures.append({"path": check["path"], "error": str(exc)})
            continue
        if status != check["status"]:
            failures.append(
                {"path": check["path"], "expected_status": check["status"], "actual_status": status}
            )
            continue
        expected_json = check.get("json")
        if expected_json is not None:
            try:
                actual = json.loads(body.decode())
            except json.JSONDecodeError:
                failures.append({"path": check["path"], "error": "response is not JSON"})
                continue
            if actual != expected_json:
                failures.append(
                    {
                        "path": check["path"],
                        "expected_json": expected_json,
                        "actual_json": actual,
                    }
                )
    print(json.dumps({"ok": not failures, "failures": failures}))
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
