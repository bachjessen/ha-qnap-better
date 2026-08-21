#!/usr/bin/env python3
"""Add labels and help text for the three tuning fields this fork adds.

Without entries in strings.json the config flow renders the new fields with
their raw keys ("scan_interval_minutes"), which is unreadable in the UI. Both
the user and reconfigure steps need them, since either can be used to change
the values.

Idempotent: running it twice leaves the file unchanged.
"""
import json
import pathlib

STRINGS = pathlib.Path(__file__).resolve().parent.parent / (
    "custom_components/qnap/strings.json"
)

LABELS = {
    "timeout": "Request timeout (seconds)",
    "scan_interval_minutes": "Poll interval (minutes)",
    "volume_every": "Fetch volume usage every N polls",
}

DESCRIPTIONS = {
    "timeout": (
        "How long to wait for each API call. Older NAS models can take several "
        "seconds to answer the volume query, and the whole update fails if any "
        "single call exceeds this."
    ),
    "scan_interval_minutes": (
        "How often to poll the NAS. Frequent polling keeps the disks spinning, "
        "so raising this lets a configured standby timeout actually apply."
    ),
    "volume_every": (
        "Volume usage is the slowest query and changes rarely, so it is fetched "
        "only every Nth poll and reused in between. 1 means fetch it every time."
    ),
}


def main():
    data = json.loads(STRINGS.read_text())
    changed = False

    for step in ("user", "reconfigure"):
        block = data.get("config", {}).get("step", {}).get(step)
        if block is None:
            print(f"  step '{step}' not present, skipped")
            continue
        fields = block.setdefault("data", {})
        descs = block.setdefault("data_description", {})
        for key, label in LABELS.items():
            if fields.get(key) != label:
                fields[key] = label
                changed = True
        for key, desc in DESCRIPTIONS.items():
            if descs.get(key) != desc:
                descs[key] = desc
                changed = True
        # Keep the keys sorted so future diffs stay readable.
        block["data"] = dict(sorted(fields.items()))
        block["data_description"] = dict(sorted(descs.items()))
        print(f"  step '{step}': {len(fields)} fields, {len(descs)} descriptions")

    if changed:
        STRINGS.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        print("strings.json updated")
    else:
        print("strings.json already up to date, nothing written")


if __name__ == "__main__":
    main()
