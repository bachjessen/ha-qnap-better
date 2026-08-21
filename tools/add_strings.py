#!/usr/bin/env python3
"""Add labels and help text for the tuning fields this fork adds.

Without entries in strings.json the config flow renders the new fields with
their raw keys ("scan_interval_minutes"), which is unreadable in the UI. Both
the user and reconfigure steps need them, since either can be used to change
the values.

Idempotent: running it twice leaves the file unchanged.
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
STRINGS = ROOT / "custom_components/qnap/strings.json"
TRANSLATION = ROOT / "custom_components/qnap/translations/en.json"

LABELS = {
    "timeout": "Request timeout (seconds)",
    "scan_interval_minutes": "Poll interval (minutes)",
    "enable_volumes": "Fetch volume usage",
    "volume_every": "Fetch volume usage every N polls",
}

DESCRIPTIONS = {
    "timeout": (
        "How long to wait for each API call. A busy or older NAS can take several "
        "seconds to answer, and the whole update fails if any single call exceeds "
        "this. Raise it if the sensors keep going unavailable."
    ),
    "scan_interval_minutes": (
        "How often to poll the NAS. Frequent polling keeps the drives spinning, so "
        "raising this lets a configured standby timeout actually apply."
    ),
    "enable_volumes": (
        "Provides the used-space sensor for each volume. Usually the slowest call "
        "by a wide margin, since the NAS has to total up the space in use. Turn "
        "this off first if the integration keeps timing out. Other calls need no "
        "switch: they stop automatically once their entities are disabled."
    ),
    "volume_every": (
        "Only applies when volume usage is enabled. Volume usage changes slowly, "
        "so it can be fetched every Nth poll and reused in between, keeping the "
        "slowest call out of most cycles. 1 means fetch it every time."
    ),
}

# Only meaningful on the reconfigure step, where an empty password keeps the
# stored one. On initial setup the password is required, so no hint is needed.
RECONFIGURE_ONLY_DESCRIPTIONS = {
    "password": "Leave empty to keep the current password.",
}

# Fields inherited from the upstream integration. Anything in strings.json that
# is neither one of these nor one of ours above is a leftover from a field this
# fork used to add and has since dropped, so it gets pruned. Without this the
# form would keep rendering labels for settings that no longer exist.
CORE_FIELDS = frozenset(
    {"host", "username", "password", "ssl", "verify_ssl", "port"}
)


def apply(path: pathlib.Path) -> bool:
    if not path.exists():
        print(f"  {path.name} not present, skipped")
        return False
    data = json.loads(path.read_text())
    changed = False

    for step in ("user", "reconfigure"):
        block = data.get("config", {}).get("step", {}).get(step)
        if block is None:
            print(f"  {path.name}: step '{step}' not present, skipped")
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
        if step == "reconfigure":
            for key, desc in RECONFIGURE_ONLY_DESCRIPTIONS.items():
                if descs.get(key) != desc:
                    descs[key] = desc
                    changed = True

        allowed_fields = CORE_FIELDS | set(LABELS)
        allowed_descs = CORE_FIELDS | set(DESCRIPTIONS) | set(
            RECONFIGURE_ONLY_DESCRIPTIONS
        )
        for key in [k for k in fields if k not in allowed_fields]:
            del fields[key]
            changed = True
            print(f"  {path.name}: step '{step}' pruned stale label {key!r}")
        for key in [k for k in descs if k not in allowed_descs]:
            del descs[key]
            changed = True
            print(f"  {path.name}: step '{step}' pruned stale description {key!r}")

        # Keep the keys sorted so future diffs stay readable.
        block["data"] = dict(sorted(fields.items()))
        block["data_description"] = dict(sorted(descs.items()))
        print(f"  {path.name}: step '{step}' -> {len(fields)} fields")

    if changed:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        print(f"  {path.name} updated")
    return changed


# strings.json may reference HA's shared translation keys as
# [%key:common::config_flow::data::host%]. Core resolves those at build time,
# but a custom integration shipped through HACS does not get that step, so the
# raw placeholder would show up in the UI. Substitute real English here.
COMMON_KEYS = {
    "[%key:common::config_flow::data::host%]": "Host",
    "[%key:common::config_flow::data::password%]": "Password",
    "[%key:common::config_flow::data::port%]": "Port",
    "[%key:common::config_flow::data::ssl%]": "Uses an SSL certificate",
    "[%key:common::config_flow::data::username%]": "Username",
    "[%key:common::config_flow::data::verify_ssl%]": "Verify SSL certificate",
    "[%key:common::config_flow::abort::already_configured_device%]": (
        "Device is already configured"
    ),
    "[%key:common::config_flow::abort::reconfigure_successful%]": (
        "Re-configuration was successful"
    ),
    "[%key:common::config_flow::error::cannot_connect%]": "Failed to connect",
    "[%key:common::config_flow::error::invalid_auth%]": "Invalid authentication",
    "[%key:common::config_flow::error::unknown%]": "Unexpected error",
}


def resolve_common(node):
    """Replace every core translation placeholder with literal English."""
    if isinstance(node, dict):
        return {k: resolve_common(v) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve_common(v) for v in node]
    if isinstance(node, str):
        return COMMON_KEYS.get(node, node)
    return node


def main():
    changed = apply(STRINGS)

    # HACS installs do not run HA's translation build step, so ship a resolved
    # en.json next to strings.json.
    TRANSLATION.parent.mkdir(parents=True, exist_ok=True)
    if STRINGS.exists():
        resolved = resolve_common(json.loads(STRINGS.read_text()))
        TRANSLATION.write_text(json.dumps(resolved, indent=2, ensure_ascii=False) + "\n")
        leftover = [
            v
            for v in json.dumps(resolved).split('"')
            if v.startswith("[%key:")
        ]
        if leftover:
            print(f"  WARNING unresolved placeholders in en.json: {leftover}")
        else:
            print("  translations/en.json written, no unresolved placeholders")

    if not changed:
        print("nothing to change in strings.json")


if __name__ == "__main__":
    main()
