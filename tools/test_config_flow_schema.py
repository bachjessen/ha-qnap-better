#!/usr/bin/env python3
"""Check the two config-flow schemas, especially the optional password.

Upstream marks the password required on the reconfigure step and then strips it
from the suggested values, so every change to an unrelated setting forces you to
retype it. This fork makes it optional there and falls back to the stored value.
These checks make sure that stays true, and that initial setup still demands it.

Run inside the HA container:
    docker exec homeassistant python3 /config/test_config_flow_schema.py
"""
import sys

FAILED = []


def check(label, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {label}: got {got!r}, want {want!r}")
    if not ok:
        FAILED.append(label)


def main():
    sys.path.insert(0, "/config/custom_components_test")
    import voluptuous as vol
    from qnap.config_flow import DATA_SCHEMA, RECONFIGURE_SCHEMA

    base = {
        "host": "1.2.3.4",
        "username": "admin",
        "password": "secret",
        "ssl": False,
        "verify_ssl": True,
        "port": 8080,
    }

    print("initial setup schema")
    out = DATA_SCHEMA(dict(base))
    check("defaults applied: timeout", out["timeout"], 30)
    check("defaults applied: interval", out["scan_interval_minutes"], 5)
    check("defaults applied: volume_every", out["volume_every"], 6)
    check("defaults applied: enable_volumes", out["enable_volumes"], True)

    no_pw = {k: v for k, v in base.items() if k != "password"}
    try:
        DATA_SCHEMA(no_pw)
        check("password required on setup", "accepted", "rejected")
    except vol.Invalid:
        check("password required on setup", "rejected", "rejected")

    print("\nreconfigure schema")
    out = RECONFIGURE_SCHEMA(dict(base))
    check("password accepted when given", out["password"], "secret")

    try:
        out = RECONFIGURE_SCHEMA(no_pw)
        check("password omitted is allowed", "password" not in out, True)
    except vol.Invalid as exc:
        check("password omitted is allowed", f"rejected: {exc}", True)

    try:
        out = RECONFIGURE_SCHEMA({**base, "password": ""})
        check("empty password is allowed", out["password"], "")
    except vol.Invalid as exc:
        check("empty password is allowed", f"rejected: {exc}", "")

    print("\nfield order (the UI renders fields in dict order)")
    expected = [
        "host",
        "username",
        "password",
        "ssl",
        "verify_ssl",
        "port",
        "timeout",
        "scan_interval_minutes",
        "enable_volumes",
        "volume_every",
    ]
    for name, schema in [("setup", DATA_SCHEMA), ("reconfigure", RECONFIGURE_SCHEMA)]:
        order = [str(k.schema) for k in schema.schema]
        check(f"{name} field order", order, expected)
        # The specific regression this guards: vol.Schema.extend appends a
        # replaced key at the end, which pushed password below every tuning
        # field in the reconfigure form.
        check(f"{name}: password sits right after username",
              order.index("password") - order.index("username"), 1)

    print("\nlong polling intervals")
    for minutes in (60, 1440, 2880, 10080):
        out = DATA_SCHEMA({**base, "scan_interval_minutes": minutes})
        check(
            f"interval={minutes} accepted",
            out["scan_interval_minutes"],
            minutes,
        )

    print("\nrange validation still bites")
    for field, bad in [
        ("timeout", 1),
        ("timeout", 500),
        ("scan_interval_minutes", 0),
        ("scan_interval_minutes", 10081),
        ("volume_every", 0),
    ]:
        try:
            DATA_SCHEMA({**base, field: bad})
            check(f"{field}={bad} rejected", "accepted", "rejected")
        except vol.Invalid:
            check(f"{field}={bad} rejected", "rejected", "rejected")

    print()
    if FAILED:
        print(f"{len(FAILED)} FAILED: {FAILED}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
