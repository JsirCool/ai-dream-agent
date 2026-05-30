from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from aidream.services import (  # noqa: E402
    _build_role_separated_dialogue_chunks,
    _extract_trigger_response_pairs,
    _parse_dialogue_turns,
    _role_is_target,
    _summarize_persona_source_treatment,
)

SCENE_PATTERN = re.compile(r"^#{1,6}\s*(.+?)\s*$", flags=re.MULTILINE)


def _scene_names(text: str) -> list[str]:
    return [match.strip() for match in SCENE_PATTERN.findall(text)]


def evaluate_material_text(text: str, target_name: str, source_name: str = "") -> dict[str, Any]:
    turns = _parse_dialogue_turns(text)
    scenes = _scene_names(text)
    pairs = _extract_trigger_response_pairs(text, target_name)
    chunks = _build_role_separated_dialogue_chunks(text, target_name)
    target_turns = [turn for turn in turns if _role_is_target(turn["role"], target_name)]
    other_role_turns = [turn for turn in turns if not _role_is_target(turn["role"], target_name)]
    treatment = _summarize_persona_source_treatment(text, target_name)

    return {
        "source_name": source_name,
        "scene_count": len(scenes),
        "turn_count": len(turns),
        "target_turn_count": len(target_turns),
        "other_role_count": len(other_role_turns),
        "trigger_response_pair_count": len(pairs),
        "chunk_count": len(chunks),
        "target_dialogue_chunk_count": sum(chunk["source_type"] == "target_dialogue" for chunk in chunks),
        "trigger_response_chunk_count": sum(chunk["source_type"] == "trigger_response" for chunk in chunks),
        "natural_interaction_count": treatment["naturalInteractionCount"],
        "camera_presentation_count": treatment["cameraPresentationCount"],
        "commercial_read_count": treatment["commercialReadCount"],
        "co_speech_count": treatment["coSpeechCount"],
        "serious_scene_count": treatment["seriousSceneCount"],
        "noise_count": treatment["noiseCount"],
        "warnings": treatment["warnings"],
    }


def combine_material_metrics(materials: list[dict[str, Any]]) -> dict[str, Any]:
    numeric_keys = [
        "scene_count",
        "turn_count",
        "target_turn_count",
        "other_role_count",
        "trigger_response_pair_count",
        "chunk_count",
        "target_dialogue_chunk_count",
        "trigger_response_chunk_count",
        "natural_interaction_count",
        "camera_presentation_count",
        "commercial_read_count",
        "co_speech_count",
        "serious_scene_count",
        "noise_count",
    ]
    combined = {key: sum(int(material.get(key, 0) or 0) for material in materials) for key in numeric_keys}
    combined["warnings"] = sorted({warning for material in materials for warning in material.get("warnings", [])})
    return combined


def validate_expectations(metrics: dict[str, Any], expectations: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    for key, minimum in expectations.get("minimums", {}).items():
        actual = int(metrics.get(key, 0) or 0)
        if actual < int(minimum):
            failures.append(f"{key}: expected >= {minimum}, got {actual}")
    for key, maximum in expectations.get("maximums", {}).items():
        actual = int(metrics.get(key, 0) or 0)
        if actual > int(maximum):
            failures.append(f"{key}: expected <= {maximum}, got {actual}")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate persona transcript structure and contamination risks.")
    parser.add_argument("--target", required=True, help="Target persona speaker name.")
    parser.add_argument("--file", action="append", required=True, help="Transcript Markdown path. Repeat for multiple files.")
    parser.add_argument("--expectations", help="Optional JSON expectations file.")
    args = parser.parse_args()

    materials = []
    for raw_path in args.file:
        path = Path(raw_path)
        materials.append(evaluate_material_text(path.read_text(encoding="utf-8"), args.target, path.name))
    combined = combine_material_metrics(materials)
    report: dict[str, Any] = {
        "target_name": args.target,
        "materials": materials,
        "combined": combined,
    }
    if args.expectations:
        expectations = json.loads(Path(args.expectations).read_text(encoding="utf-8"))
        failures = validate_expectations(combined, expectations)
        report["expectations"] = {
            "path": str(args.expectations),
            "passed": not failures,
            "failures": failures,
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report.get("expectations", {}).get("failures") else 0


if __name__ == "__main__":
    raise SystemExit(main())
