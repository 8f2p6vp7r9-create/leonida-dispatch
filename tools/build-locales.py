"""Build the VISE catalogs and the licensed glyph assets from locales/*.json.

Usage: python tools/build-locales.py --font path/to/NotoSansCJKsc-Regular.otf --license path/to/OFL.txt
Python dependencies for the glyph generation: Pillow.
The game only loads the selected language. Catalog JSON files are the translation source of truth.
"""
import argparse
import collections
import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = json.loads((ROOT / "locales/languages.json").read_text(encoding="utf-8"))
LANGUAGES = {item["id"]: item["suffix"] for item in REGISTRY}
SLOT = re.compile(r"\{(\d+)\}")
MAGIC = re.compile(r"([%^$().\[\]*+?\-])")


def lua(value):
    # JSON's quotes and escapes for these strings are also valid in Luau.
    return json.dumps(value, ensure_ascii=False)


def ascii_lower(value):
    return value.translate(str.maketrans("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz"))


def rule(source, target):
    pieces = SLOT.split(source)
    numbers = [int(x) for x in pieces[1::2]]
    if numbers != list(range(1, len(numbers) + 1)):
        raise ValueError(f"Unordered source placeholders: {source}")
    if sorted(SLOT.findall(source)) != sorted(SLOT.findall(target)):
        raise ValueError(f"Changed placeholders: {source} => {target}")
    fixed = pieces[::2]
    anchor = max(fixed, key=len)
    if len(re.sub(r"[^A-Za-zÀ-ÿ]", "", anchor)) < 3:
        return None
    pattern = "^" + "(.-)".join(MAGIC.sub(r"%\1", part) for part in fixed) + "$"
    return pattern, anchor, target


def pack(values, path):
    exact, prefixes, suffixes, other, fragments = {}, collections.defaultdict(list), collections.defaultdict(list), [], []
    for source, target in values.items():
        if SLOT.search(source):
            entry = rule(source, target)
            if entry is None:
                continue
            if not source.startswith("{"):
                prefixes[source[0]].append(entry)
            elif not source.endswith("}"):
                suffixes[source[-1]].append(entry)
            else:
                other.append(entry)
        else:
            exact[ascii_lower(source)] = target
            if len(source.strip()) >= 5 and source.endswith(" ") and source != target:
                fragments.append((source, target, True))
            elif len(source.strip()) >= 5 and source.startswith(" ") and source != target:
                fragments.append((source, target, False))

    # Keep every generated Luau source below VISE's 256 KiB source limit.
    # Large catalogs are divided into modules, then merged by the public loader.
    limit = 220 * 1024
    items = []
    for key, value in sorted(exact.items()):
        items.append(("exact", f"        [{lua(key)}] = {lua(value)},"))
    for name, buckets in (("prefixes", prefixes), ("suffixes", suffixes)):
        for key, rules in sorted(buckets.items()):
            lines = [f"        [{lua(key)}] = {{"]
            for pattern, anchor, text in sorted(rules, key=lambda x: -len(x[1])):
                lines.append(f"            {{ {lua(pattern)}, {lua(anchor)}, {lua(text)} }},")
            lines.append("        },")
            items.append((name, "\n".join(lines)))
    for pattern, anchor, text in sorted(other, key=lambda x: -len(x[1])):
        items.append(("other", f"        {{ {lua(pattern)}, {lua(anchor)}, {lua(text)} }},"))
    for source, target, prefix in sorted(fragments, key=lambda x: -len(x[0])):
        items.append(("fragments", f"        {{ {lua(source)}, {lua(target)}, {str(prefix).lower()} }},"))
    
    def render(group):
        sections = {name: [] for name in ("exact", "prefixes", "suffixes", "other", "fragments")}
        for name, line in group:
            sections[name].append(line)
        lines = ["-- Generated catalog part. Edit locales/*.json and rebuild.", "return {"]
        for name, entries in sections.items():
            lines.append(f"    {name} = {{")
            lines.extend(entries)
            lines.append("    },")
        lines.extend(["}", ""])
        return "\n".join(lines)

    groups, current = [], []
    for item in items:
        candidate = current + [item]
        if current and len(render(candidate).encode("utf-8")) > limit:
            groups.append(current)
            current = [item]
        else:
            current = candidate
    if current or not groups:
        groups.append(current)

    for stale in path.parent.glob(path.stem + "_part_*.luau"):
        stale.unlink()
    if len(groups) == 1 and len(render(groups[0]).encode("utf-8")) < 262144:
        path.write_text(render(groups[0]).replace(
            "-- Generated catalog part. Edit locales/*.json and rebuild.",
            "-- Generated from locales/*.json. Edit the JSON and rebuild."
        ), encoding="utf-8", newline="\n")
        print(f"{path.stem}: single module, {path.stat().st_size} bytes")
        return

    part_names = []
    for index, group in enumerate(groups, 1):
        part = path.with_name(f"{path.stem}_part_{index}.luau")
        part.write_text(render(group), encoding="utf-8", newline="\n")
        if part.stat().st_size >= 262144:
            raise ValueError(f"Catalog part exceeds VISE source limit: {part.name}")
        part_names.append(part.stem)

    lines = ["-- Generated loader. Edit locales/*.json and rebuild.", "local result = { exact = {}, prefixes = {}, suffixes = {}, other = {}, fragments = {} }"]
    for name in part_names:
        lines.append(f'local part = require("leonida_dispatch/langues/{name}")')
        for section in ("exact", "prefixes", "suffixes"):
            lines.append(f"for key, value in pairs(part.{section}) do result.{section}[key] = value end")
        for section in ("other", "fragments"):
            lines.append(f"for _, value in ipairs(part.{section}) do table.insert(result.{section}, value) end")
    lines.extend(["return result", ""])
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"{path.stem}: {len(groups)} parts, loader {path.stat().st_size} bytes")


def font_assets(catalogs, font_path, license_path, fallback_font_path=None):
    from PIL import Image, ImageDraw, ImageFont
    from fontTools.ttLib import TTCollection, TTFont
    size, atlas_width, atlas_height = 40, 2048, 2048

    def load_font(path):
        # BASIC avoids RAQM layout failures on isolated game glyphs/control symbols.
        image_font = ImageFont.truetype(str(path), size, layout_engine=ImageFont.Layout.BASIC)
        if str(path).lower().endswith(".ttc"):
            collection = TTCollection(str(path))
            cmap = set().union(*(set(table.cmap) for face in collection.fonts
                                 for table in face["cmap"].tables if table.isUnicode()))
        else:
            face = TTFont(str(path))
            cmap = set().union(*(set(table.cmap) for table in face["cmap"].tables if table.isUnicode()))
        return image_font, cmap

    primary = load_font(font_path)
    fallback = load_font(fallback_font_path) if fallback_font_path else None
    extended = set(range(32, 127)) | set(range(160, 384)) | set(range(0x2000, 0x2070)) | {0xFFFD}
    # Source keys can also be displayed as a fallback; include them alongside translations.
    for values in catalogs.values():
        for source, target in values.items():
            extended.update(ord(c) for c in source + target if ord(c) >= 32)
    folder = ROOT / "scripts" / "leonida_dispatch" / "locale"
    glyph_folder = folder / "glyphs"
    glyph_folder.mkdir(parents=True, exist_ok=True)
    destination_license = folder / "OFL.txt"
    if Path(license_path).resolve() != destination_license.resolve():
        shutil.copyfile(license_path, destination_license)
    atlas = Image.new("RGBA", (atlas_width, atlas_height))
    page, x, y, row_height = 1, 2, 2, 0
    metrics = {}
    for code in sorted(extended):
        c = chr(code)
        selected = primary if code in primary[1] else (
            fallback if fallback is not None and code in fallback[1] else primary
        )
        font = selected[0]
        left, top, right, bottom = font.getbbox(c, anchor="ls")
        advance = round(font.getlength(c), 2)
        w, h = max(0, right - left), max(0, bottom - top)
        if w == 0 or h == 0 or c.isspace():
            metrics[code] = [1, 0, 0, 0, 0, left, top, advance]
            continue
        glyph = Image.new("RGBA", (w, h))
        ImageDraw.Draw(glyph).text((-left, -top), c, font=font, anchor="ls", fill=(255, 255, 255, 255))
        if x + w + 2 > atlas_width:
            x, y, row_height = 2, y + row_height + 2, 0
        if y + h + 2 > atlas_height:
            atlas.save(folder / f"atlas_{page}.png", optimize=True)
            page, x, y, row_height = page + 1, 2, 2, 0
            atlas = Image.new("RGBA", (atlas_width, atlas_height))
        atlas.paste(glyph, (x, y))
        glyph.save(glyph_folder / f"{code}.png")
        metrics[code] = [page, x, y, w, h, left, top, advance]
        x += w + 2
        row_height = max(row_height, h)
    atlas.save(folder / f"atlas_{page}.png", optimize=True)
    lines = ["-- Noto Sans CJK SC (SIL Open Font License 1.1). Generated; do not edit.",
             f"return {{ size = {size}, width = {atlas_width}, height = {atlas_height}, glyphs = {{"]
    for code, values in sorted(metrics.items()):
        lines.append(f"    [{code}] = {{ {', '.join(map(str, values))} }},")
    lines.extend(["} }", ""])
    (ROOT / "scripts/lib/leonida_dispatch/langues/locale_glyphs.luau").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"{len(metrics)} glyphs, {page} atlas page(s)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path)
    parser.add_argument("--license", type=Path)
    parser.add_argument("--fallback-font", type=Path,
                        help="Fallback font for characters missing from the primary font")
    args = parser.parse_args()
    catalogs = {}
    for code, suffix in LANGUAGES.items():
        values = json.loads((ROOT / "locales" / f"{code}.json").read_text(encoding="utf-8"))
        catalogs[code] = values
        path = ROOT / "scripts/lib/leonida_dispatch/langues" / f"lang_{suffix}.luau"
        pack(values, path)
        print(f"{code}: {len(values)} messages, {path.stat().st_size} bytes")
    registry_lines = ["-- Generated from locales/languages.json.", "return {"]
    for item in REGISTRY:
        registry_lines.append("    { id = " + lua(item["id"]) + ", name = " + lua(item["name"]) +
                              ", load = function() return require(" + lua("leonida_dispatch/langues/lang_" + item["suffix"]) + ") end },")
    registry_lines.extend(["}", ""])
    (ROOT / "scripts/lib/leonida_dispatch/langues/languages.luau").write_text("\n".join(registry_lines), encoding="utf-8", newline="\n")
    launcher_catalogs = {}
    for item in REGISTRY:
        code = item["id"]
        launcher_catalogs[code] = json.loads((ROOT / "locales/launcher" / f"{code}.json").read_text(encoding="utf-8"))
    launcher_baseline = set(launcher_catalogs["fr"])
    if any(set(values) != launcher_baseline for values in launcher_catalogs.values()):
        raise ValueError("Launcher translation keys do not match")
    (ROOT / "installer/launcher-locales.json").write_text(json.dumps(launcher_catalogs, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # Keep launcher language choices generated from the same registry as the game.
    keys = ", ".join(lua(item["id"]) for item in REGISTRY)
    names = ", ".join(lua(item["name"]) for item in REGISTRY)
    (ROOT / "installer/LauncherLanguages.cs").write_text(
        "// Generated from locales/languages.json.\nstatic class LauncherLanguages\n{\n"
        "    public static readonly string[] Codes = { " + keys + " };\n"
        "    public static readonly string[] Names = { " + names + " };\n}\n", encoding="utf-8-sig")
    manifest = ROOT / "mods.json"
    values = json.loads(manifest.read_text(encoding="utf-8"))
    values["files"] = [name for name in values["files"] if not name.startswith("scripts/lib/leonida_dispatch/langues/lang_")]
    required = ["scripts/lib/leonida_dispatch/langues/languages.luau", "scripts/lib/leonida_dispatch/langues/locale.luau",
                "scripts/lib/leonida_dispatch/langues/locale_font.luau", "scripts/lib/leonida_dispatch/langues/locale_glyphs.luau",
                "scripts/leonida_dispatch/locale/"]
    required.extend("scripts/lib/leonida_dispatch/langues/lang_" + suffix + ".luau" for suffix in LANGUAGES.values())
    required.extend(str(item.relative_to(ROOT)) for suffix in LANGUAGES.values() for item in (ROOT / "scripts/lib/leonida_dispatch/langues").glob("lang_" + suffix + "_part_*.luau"))
    for name in required:
        if name not in values["files"]: values["files"].append(name)
    manifest.write_text(json.dumps(values, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    baseline = set(catalogs["fr"])
    for code, values in catalogs.items():
        keys = set(values)
        missing = baseline - keys
        extra = keys - baseline
        # Russian may intentionally add source strings for newly translated
        # dispatch content; every baseline key must still be present.
        if missing or (extra and code != "ru"):
            raise ValueError(f"Missing or extra message keys in {code}")
    if args.font and args.license:
        font_assets(catalogs, args.font, args.license, args.fallback_font)
    elif args.font or args.license or args.fallback_font:
        parser.error("--font and --license must be used together; --fallback-font is optional")
    # a character without its picture shows as "?" in the game
    known = {int(code) for code in re.findall(r"^    \[(\d+)\] =", (ROOT / "scripts/lib/leonida_dispatch/langues/locale_glyphs.luau").read_text(encoding="utf-8"), re.M)}
    missing = sorted({c for values in catalogs.values() for text in values.values() for c in text if ord(c) >= 32 and ord(c) not in known})
    if missing:
        raise SystemExit("Glyphs missing, rebuild with --font and --license (locales/README.md): " + " ".join(missing))


if __name__ == "__main__":
    main()
