from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE_URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765"


def request(method: str, path: str, payload: dict | None = None) -> dict:
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = json.loads(exc.read().decode("utf-8"))
        raise RuntimeError(json.dumps(detail, ensure_ascii=False)) from exc


def main() -> None:
    health = request("GET", "/api/health")
    versions = request("GET", "/api/versions")["versions"]
    version = next((item for item in versions if item["version_no"] == "V1.0"), None)
    if not version:
        version = request(
            "POST",
            "/api/versions",
            {"version_id": "v1_0", "version_no": "V1.0", "version_name": "基础人设智能体版"},
        )
    chat = request(
        "POST",
        "/api/agent/chat",
        {
            "version_id": version["version_id"],
            "channel": "test_console",
            "user_input": "这个药能不能吃？",
            "context": {"scenario": "medicine_identification"},
        },
    )
    trace = request("GET", f"/api/conversations/{chat['conversation_id']}/trace")
    try:
        snapshot = request("POST", f"/api/versions/{version['version_id']}/snapshot", {"snapshot_type": "smoke"})
    except RuntimeError:
        snapshot = request("GET", f"/api/versions/{version['version_id']}/snapshot?snapshot_type=smoke")
    print(
        json.dumps(
            {
                "health": health,
                "chat_trace_id": chat["trace_id"],
                "risk_level": chat["risk_level"],
                "observation_count": len(trace["observation_logs"]),
                "snapshot_id": snapshot["snapshot_id"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
