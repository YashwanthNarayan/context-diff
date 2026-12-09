#!/usr/bin/env python3
"""Classify changes between two Tracecarry packs without printing their questions."""
from __future__ import annotations
import argparse
from dataclasses import dataclass
import json
import os
from pathlib import Path
import stat
import sys

HEADER = "Optional reference data follows in JSON."
DELIMITER = "\n\nMy request (unchanged):\n"
MAX_BYTES = 1024 * 1024
REQUIRED = frozenset(("project", "facts", "missing", "conflicting_slots", "omitted_by_budget"))
FIELDS = ("source", "effective", "value")
EVIDENCE_FIELDS = ("source", "excerpt")


class PackError(ValueError):
    pass


@dataclass(frozen=True)
class Pack:
    header: str
    payload: dict
    question: str
    raw: bytes


def distinct_object(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise PackError("duplicate JSON key")
        result[key] = val
    return result


def reject_constant(_constant):
    raise PackError("non-finite JSON number")


def valid_text(value):
    return isinstance(value, str) and bool(value.strip()) and not any(
        0xD800 <= ord(ch) <= 0xDFFF for ch in value
    )


def check_string_list(obj):
    return isinstance(obj, list) and all(valid_text(x) for x in obj) and len(set(obj)) == len(obj)


def check_record(item, fields):
    return isinstance(item, dict) and set(item) == set(fields) and all(valid_text(item[x]) for x in fields)


def parse(data: bytes) -> Pack:
    if len(data) > MAX_BYTES:
        raise PackError("pack exceeds 1 MiB")
    try:
        text = data.decode("utf-8")
    except UnicodeError as exc:
        raise PackError("pack must be UTF-8") from exc
    header, sep, body = text.partition("\n")
    if not sep or not header.startswith(HEADER):
        raise PackError("not a Tracecarry pack header")
    payload_text, sep, question = body.partition(DELIMITER)
    if not sep:
        raise PackError("missing exact original-question marker")
    try:
        payload = json.loads(payload_text, object_pairs_hook=distinct_object, parse_constant=reject_constant)
    except PackError:
        raise
    except (ValueError, RecursionError) as exc:
        raise PackError("invalid JSON in the context section") from exc
    if not isinstance(payload, dict) or not REQUIRED <= payload.keys() <= REQUIRED | {"unverified_evidence"}:
        raise PackError("unsupported context schema; refusing to ignore unknown or missing fields")
    if not valid_text(payload["project"]):
        raise PackError("invalid project")
    if type(payload["omitted_by_budget"]) is not int or payload["omitted_by_budget"] < 0:
        raise PackError("invalid omitted-by-budget count")
    for label in ("missing", "conflicting_slots"):
        if not check_string_list(payload[label]):
            raise PackError("invalid or duplicate slot in " + label)
    excluded = [set(payload[label]) for label in ("missing", "conflicting_slots")]
    facts = payload["facts"]
    if not isinstance(facts, dict) or any(
        not valid_text(slot) or not check_record(item, FIELDS) for slot, item in facts.items()
    ):
        raise PackError("invalid approved fact record")
    if excluded[0] & excluded[1] or any(set(facts) & field for field in excluded):
        raise PackError("fact, missing, and conflict slots overlap")
    evidence = payload.get("unverified_evidence", [])
    if not isinstance(evidence, list) or any(not check_record(i, EVIDENCE_FIELDS) for i in evidence):
        raise PackError("invalid unverified excerpt")
    if len({item["source"] for item in evidence}) != len(evidence):
        raise PackError("duplicate unverified source")
    return Pack(header, payload, question, data)


def load(path: str) -> Pack:
    flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise PackError("input must be a regular file")
            return parse(stream.read(MAX_BYTES + 1))
    except OSError as exc:
        raise PackError("could not read local input") from exc


def map_diff(old, new, fields, show):
    added, removed = sorted(new.keys() - old.keys()), sorted(old.keys() - new.keys())
    changed = []
    for key in sorted(old.keys() & new.keys()):
        edits = {}
        for field in fields:
            if old[key][field] != new[key][field]:
                edits[field] = {"before": old[key][field], "after": new[key][field]} if show or field not in {"value", "excerpt"} else None
        if edits:
            changed.append({"key": key, "fields": edits})
    def entries(keys, rows):
        return [{"key": key, "record": {f: rows[key][f] for f in fields if show or f not in {"value", "excerpt"}}} for key in keys]
    return {"added": entries(added, new), "removed": entries(removed, old), "changed": changed}


def set_delta(before, after):
    old, new = set(before), set(after)
    return {"added": sorted(new-old), "removed": sorted(old-new)}


def compare(old: Pack, new: Pack, show_values=False, strict_order=False) -> dict:
    a, b = old.payload, new.payload
    ea, eb = ({item["source"]: item for item in p.get("unverified_evidence", [])} for p in (a,b))
    facts = map_diff(a["facts"], b["facts"], FIELDS, show_values)
    evidence = map_diff(ea, eb, ("excerpt",), show_values)
    missing = set_delta(a["missing"], b["missing"])
    conflicts = set_delta(a["conflicting_slots"], b["conflicting_slots"])
    project = {"before": a["project"], "after": b["project"]} if a["project"] != b["project"] else None
    omitted = ({"before": a["omitted_by_budget"], "after": b["omitted_by_budget"]}
               if a["omitted_by_budget"] != b["omitted_by_budget"] else None)
    reordered = [x for x in ea if x in eb] != [x for x in eb if x in ea]
    question_changed = old.question != new.question
    header_changed = old.header != new.header
    changed = (any(facts.values()) or any(evidence.values()) or any(missing.values())
               or any(conflicts.values()) or project is not None or omitted is not None
               or question_changed or header_changed or (strict_order and reordered))
    return {"material_change": bool(changed), "bytes_changed": old.raw != new.raw,
            "project_change": project, "question_changed": question_changed, "header_changed": header_changed,
            "approved_facts": facts, "unverified_excerpts": evidence, "excerpt_order_changed": reordered,
            "missing": missing, "conflicting_slots": conflicts, "omitted_by_budget_change": omitted}


def quoted(text):
    return json.dumps(text, ensure_ascii=True)


def pair(old_new):
    return f'{quoted(old_new["before"])} -> {quoted(old_new["after"])}'


def render(result):
    if result["material_change"]:
        lines = ["Material change detected."]
    elif result["bytes_changed"]:
        lines = ["No material change detected; text bytes differ (serialization or order)."]
    else:
        lines = ["Identical packs."]
    if result["project_change"] is not None:
        lines.append("Project: " + pair(result["project_change"]))
    if result["header_changed"]:
        lines.append("Preamble instructions changed; text hidden.")
    if result["question_changed"]:
        lines.append("Original question changed; text hidden.")
    else:
        lines.append("Original question unchanged; text hidden.")
    for label, group in (("Approved fact", "approved_facts"), ("Unverified excerpt", "unverified_excerpts")):
        diff = result[group]
        for act in ("added", "removed", "changed"):
            for item in diff[act]:
                if "record" in item:
                    details = ", ".join(f"{k}={quoted(v)}" for k,v in item["record"].items())
                else:
                    details = ", ".join(k + (": " + pair(v) if v else " (changed, hidden)") for k,v in item["fields"].items())
                lines.append(f"{label} {act}: {quoted(item['key'])}" + (f" ({details})" if details else ""))
    if result["excerpt_order_changed"]:
        lines.append("Unverified excerpts were reordered. Order can affect how a model weighs context.")
    for label, group in (("Missing slot", "missing"), ("Conflicting slot", "conflicting_slots")):
        for act in ("added", "removed"):
            for slot in result[group][act]:
                lines.append(f"{label} {act}: {quoted(slot)}")
    if result["omitted_by_budget_change"] is not None:
        lines.append("Count omitted by budget: " + pair(result["omitted_by_budget_change"]))
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, epilog="Exit: 0 no material change; 1 material change; 2 invalid input.")
    p.add_argument("before", metavar="BEFORE")
    p.add_argument("after", metavar="AFTER")
    p.add_argument("--json", action="store_true", help="output a machine-readable report")
    p.add_argument("--show-values", action="store_true", help="include fact values and excerpt text in this report")
    p.add_argument("--strict-order", action="store_true", help="treat relative reordering of shared excerpts as material")
    opts = p.parse_args(argv)
    try:
        before = load(opts.before)
    except PackError as exc:
        p.exit(2, f"context-diff: BEFORE: {exc}\n")
    try:
        after = load(opts.after)
    except PackError as exc:
        p.exit(2, f"context-diff: AFTER: {exc}\n")
    output = compare(before, after, opts.show_values, opts.strict_order)
    print(json.dumps(output, ensure_ascii=True, indent=2) if opts.json else render(output))
    return int(output["material_change"])


if __name__ == "__main__":
    raise SystemExit(main())
