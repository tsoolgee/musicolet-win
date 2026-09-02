#!/usr/bin/env python3
"""Read an APK/XAPK and write out a full map of its user interface.

    python tools/apk_ui_spec.py "Musicolet ... .xapk" -o spec/

Produces:
    spec/apk_spec.json    machine readable: screens, widgets, menus, strings
    spec/apk_spec.md      the same thing to read

Only structure and label text are extracted - it is a specification of what the
screens contain, used as a reference for building the desktop UI. No code and
no graphics are copied.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).parent))
from axml import Arsc, BinaryXml, Node   # noqa: E402

REF = re.compile(r"^@0x([0-9a-f]{8})$")

# Widget classes worth calling out as "something you can press".
CLICKABLE = (
    "Button", "ImageButton", "ImageView", "CheckBox", "RadioButton", "Switch",
    "FloatingActionButton", "Chip", "TabItem", "MenuItem", "Spinner",
    "SeekBar", "Slider", "ToggleButton", "MaterialButton", "AppCompatButton",
    "AppCompatImageButton", "CompoundButton",
)
TEXTY = ("TextView", "EditText", "AutoCompleteTextView", "CheckedTextView")


class ApkReader:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.zips: list[zipfile.ZipFile] = []
        self.arsc: Arsc | None = None
        self._open(path)

    def _open(self, path: Path) -> None:
        outer = zipfile.ZipFile(path)
        names = outer.namelist()
        if any(n.endswith(".apk") for n in names):        # an XAPK bundle
            import io
            for name in names:
                if name.endswith(".apk"):
                    self.zips.append(zipfile.ZipFile(io.BytesIO(outer.read(name))))
        else:
            self.zips.append(outer)

        for zf in self.zips:
            if "resources.arsc" in zf.namelist():
                try:
                    arsc = Arsc(zf.read("resources.arsc"))
                except Exception as exc:                   # pragma: no cover
                    print("  ! resources.arsc:", exc, file=sys.stderr)
                    continue
                if self.arsc is None:
                    self.arsc = arsc
                else:
                    # Splits carry the extra locales; merge them in.
                    for res_id, record in arsc.entries.items():
                        target = self.arsc.entries.setdefault(res_id, record)
                        target["values"].update(record["values"])
                        target["name"] = target["name"] or record["name"]

    def names(self, prefix: str = "") -> list[str]:
        seen: list[str] = []
        for zf in self.zips:
            for name in zf.namelist():
                if name.startswith(prefix) and name not in seen:
                    seen.append(name)
        return seen

    def read(self, name: str) -> bytes | None:
        for zf in self.zips:
            try:
                return zf.read(name)
            except KeyError:
                continue
        return None

    # -- resolving ----------------------------------------------------------
    def resolve(self, value: Any, language: str = "default") -> Any:
        if not isinstance(value, str):
            return value
        m = REF.match(value)
        if not m or self.arsc is None:
            return value
        res_id = int(m.group(1), 16)
        record = self.arsc.lookup(res_id)
        if record is None:
            return value
        if record["type"] in ("string", "plurals"):
            text = self.arsc.text(res_id, language)
            if isinstance(text, str) and text:
                return text
        return f"@{record['type']}/{record['name']}" if record["name"] else value

    def res_name(self, value: Any) -> str:
        if not isinstance(value, str):
            return ""
        m = REF.match(value)
        if not m or self.arsc is None:
            return ""
        record = self.arsc.lookup(int(m.group(1), 16))
        if record is None:
            return ""
        return f"{record['type']}/{record['name']}"


def short(tag: str) -> str:
    return tag.rsplit(".", 1)[-1]


def describe(reader: ApkReader, node: Node) -> dict[str, Any]:
    """Turn one widget into the facts that matter for a UI spec."""
    attrs = node.attrs
    out: dict[str, Any] = {"class": short(node.tag)}

    ident = reader.res_name(attrs.get("android:id", ""))
    if ident:
        out["id"] = ident.split("/", 1)[-1]

    for key, label in (("android:text", "text"),
                       ("android:hint", "hint"),
                       ("android:contentDescription", "description"),
                       ("android:title", "title"),
                       ("android:summary", "summary")):
        raw = attrs.get(key)
        if raw in (None, ""):
            continue
        english = reader.resolve(raw, "default")
        hebrew = reader.resolve(raw, "iw")
        if isinstance(english, str) and english.startswith("@"):
            continue
        out[label] = english
        if isinstance(hebrew, str) and hebrew and hebrew != english:
            out[label + "_he"] = hebrew

    for key, label in (("android:src", "icon"), ("android:srcCompat", "icon"),
                       ("app:srcCompat", "icon"), ("android:drawableStart", "icon")):
        name = reader.res_name(attrs.get(key, ""))
        if name:
            out["icon"] = name.split("/", 1)[-1]
            break

    if attrs.get("android:onClick"):
        out["onClick"] = attrs["android:onClick"]
    if attrs.get("android:clickable") is True:
        out["clickable"] = True
    cls = out["class"]
    if any(cls.endswith(c) or c in cls for c in CLICKABLE):
        out["pressable"] = True
    elif cls in TEXTY:
        out["pressable"] = False
    return out


def collect(reader: ApkReader, node: Node, depth: int = 0) -> list[dict[str, Any]]:
    rows = []
    entry = describe(reader, node)
    entry["depth"] = depth
    rows.append(entry)
    for child in node.children:
        rows.extend(collect(reader, child, depth + 1))
    return rows


def interesting(entry: dict[str, Any]) -> bool:
    """Keep the things a person interacts with or reads."""
    if entry.get("pressable"):
        return True
    if any(k in entry for k in ("text", "hint", "title", "description", "onClick")):
        return True
    return False


def parse_manifest(reader: ApkReader) -> dict[str, Any]:
    # A bundle carries one manifest per split; only the base lists components,
    # so take whichever one actually describes the app.
    best: dict[str, Any] = {}
    for zf in reader.zips:
        try:
            raw = zf.read("AndroidManifest.xml")
        except KeyError:
            continue
        try:
            found = _manifest_of(raw)
        except Exception:
            continue
        if len(found.get("activities", [])) >= len(best.get("activities", [])):
            best = found
    return best


def _manifest_of(raw: bytes) -> dict[str, Any]:
    xml = BinaryXml(raw)
    result: dict[str, Any] = {"activities": [], "services": [], "receivers": [],
                              "providers": [], "permissions": []}
    if xml.root is None:
        return result
    for node in xml.root.walk():
        tag = node.tag
        name = node.attrs.get("android:name", "")
        if tag == "activity":
            result["activities"].append(name)
        elif tag == "service":
            result["services"].append(name)
        elif tag == "receiver":
            result["receivers"].append(name)
        elif tag == "provider":
            result["providers"].append(name)
        elif tag == "uses-permission":
            result["permissions"].append(name)
        elif tag == "manifest":
            result["package"] = node.attrs.get("package", "")
            result["versionName"] = node.attrs.get("android:versionName", "")
            result["versionCode"] = node.attrs.get("android:versionCode", "")
    return result


def parse_tree(reader: ApkReader, name: str) -> list[dict[str, Any]] | None:
    raw = reader.read(name)
    if raw is None:
        return None
    try:
        xml = BinaryXml(raw)
    except Exception:
        return None
    if xml.root is None:
        return None
    return collect(reader, xml.root)


def all_strings(reader: ApkReader) -> list[dict[str, str]]:
    if reader.arsc is None:
        return []
    rows = []
    for res_id, record in sorted(reader.arsc.entries.items()):
        if record["type"] != "string":
            continue
        values = record["values"]
        english = values.get("default")
        hebrew = values.get("iw") or values.get("he")
        if not isinstance(english, str) and not isinstance(hebrew, str):
            continue
        rows.append({
            "name": record["name"],
            "en": english if isinstance(english, str) else "",
            "he": hebrew if isinstance(hebrew, str) else "",
        })
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("apk", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=Path("spec"))
    args = ap.parse_args()

    reader = ApkReader(args.apk)
    args.out.mkdir(parents=True, exist_ok=True)
    print(f"opened {args.apk.name}: {len(reader.zips)} apk(s), "
          f"{len(reader.arsc.entries) if reader.arsc else 0} resources")

    manifest = parse_manifest(reader)
    print(f"manifest: {manifest.get('package')} {manifest.get('versionName')}, "
          f"{len(manifest.get('activities', []))} activities")

    layouts: dict[str, list[dict[str, Any]]] = {}
    for name in sorted(reader.names("res/layout")):
        rows = parse_tree(reader, name)
        if rows:
            layouts[name] = rows
    print(f"layouts: {len(layouts)}")

    menus: dict[str, list[dict[str, Any]]] = {}
    for name in sorted(reader.names("res/menu")):
        rows = parse_tree(reader, name)
        if rows:
            menus[name] = rows
    print(f"menus: {len(menus)}")

    prefs: dict[str, list[dict[str, Any]]] = {}
    for name in sorted(reader.names("res/xml")):
        rows = parse_tree(reader, name)
        if rows and any("title" in r for r in rows):
            prefs[name] = rows
    print(f"preference screens: {len(prefs)}")

    strings = all_strings(reader)
    translated = sum(1 for s in strings if s["he"])
    print(f"strings: {len(strings)} ({translated} with Hebrew)")

    widget_counts = Counter()
    for rows in layouts.values():
        for row in rows:
            widget_counts[row["class"]] += 1

    spec = {
        "source": args.apk.name,
        "manifest": manifest,
        "layouts": {k: [r for r in v if interesting(r)] for k, v in layouts.items()},
        "layouts_full": layouts,
        "menus": menus,
        "preferences": prefs,
        "strings": strings,
        "widget_counts": widget_counts.most_common(),
    }
    json_path = args.out / "apk_spec.json"
    json_path.write_text(json.dumps(spec, indent=1, ensure_ascii=False), "utf-8")
    print("wrote", json_path)

    write_markdown(spec, args.out / "apk_spec.md")
    print("wrote", args.out / "apk_spec.md")
    return 0


def write_markdown(spec: dict[str, Any], path: Path) -> None:
    out: list[str] = []
    man = spec["manifest"]
    out.append(f"# UI spec - {spec['source']}\n")
    out.append(f"- package: `{man.get('package')}`  version {man.get('versionName')} "
               f"(build {man.get('versionCode')})")
    out.append(f"- activities: {len(man.get('activities', []))}, "
               f"services: {len(man.get('services', []))}")
    out.append(f"- layouts: {len(spec['layouts'])}, menus: {len(spec['menus'])}, "
               f"strings: {len(spec['strings'])}\n")

    out.append("## Activities\n")
    for name in man.get("activities", []):
        out.append(f"- `{name}`")
    out.append("")

    out.append("## Menus\n")
    for name, rows in spec["menus"].items():
        out.append(f"### `{name}`\n")
        for row in rows:
            if row["class"] == "menu":
                continue
            label = row.get("title_he") or row.get("title") or row.get("id", "")
            en = row.get("title", "")
            extra = f"  *(en: {en})*" if row.get("title_he") and en else ""
            out.append(f"- {'  ' * max(0, row['depth'] - 1)}**{label}**"
                       f" `{row.get('id', '')}`{extra}")
        out.append("")

    out.append("## Screens (layouts with interactive parts)\n")
    for name, rows in spec["layouts"].items():
        pressable = [r for r in rows if r.get("pressable")]
        labelled = [r for r in rows if r.get("text") or r.get("title")]
        if not pressable and not labelled:
            continue
        out.append(f"### `{name}`\n")
        for row in rows:
            indent = "  " * max(0, row["depth"] - 1)
            bits = [f"`{row['class']}`"]
            if row.get("id"):
                bits.append(f"id=`{row['id']}`")
            for key in ("text_he", "text", "hint_he", "hint", "description_he",
                        "description", "icon"):
                if row.get(key):
                    bits.append(f"{key}=\"{row[key]}\"")
            out.append(f"- {indent}" + "  ".join(bits))
        out.append("")

    out.append("## Preference screens\n")
    for name, rows in spec["preferences"].items():
        out.append(f"### `{name}`\n")
        for row in rows:
            label = row.get("title_he") or row.get("title")
            if not label:
                continue
            summary = row.get("summary_he") or row.get("summary") or ""
            out.append(f"- {'  ' * max(0, row['depth'] - 1)}**{label}**"
                       + (f" - {summary}" if summary else ""))
        out.append("")

    path.write_text("\n".join(out), "utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
