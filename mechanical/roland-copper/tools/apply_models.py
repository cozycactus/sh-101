"""Task 5e (ruling R57): give board footprints the (model ...) entries of their library footprints, at text level.

usage: apply_models.py <pcb> [REF,REF,...]      (edits <pcb> IN PLACE: candidate copies only)
       default refs: RV9, RV10-RV21, RV24, S2, S3, S6, S7, SW4, SW5 (the parts whose footprints got the
       lib/3dmodels/sh101_made STEP models; RV22/RV23/RV25 keep Bourns' PTL30 model)

For each ref the board block's model entries are replaced by the library footprint's (lib/footprints/<lib>.pretty,
found next to the project like KiCad's ${KIPRJMOD}/../lib), indented one level deeper, right after the block's
"(embedded_fonts no)" line, where KiCad writes them.  Nothing else in the block or the file changes; a second run
changes nothing.  Stdlib only; never loads or saves the board with pcbnew.
"""
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from splice import blocks_by_ref  # noqa: E402

REFS = (["RV9"] + [f"RV{i}" for i in range(10, 22)] + ["RV24", "S2", "S3", "S6", "S7", "SW4", "SW5"])
_LIB_MODEL = re.compile(r"\n\t\(model [^\n]*\n(?:\t\t[^\n]*\n)*\t\)")
_BOARD_MODEL = re.compile(r"\n\t\t\(model [^\n]*\n(?:\t\t\t[^\n]*\n)*\t\t\)")
_FONTS = "\n\t\t(embedded_fonts no)"


def lib_models(lib_dir, fpid):
    lib, name = fpid.split(":", 1)
    text = (lib_dir / f"{lib}.pretty" / f"{name}.kicad_mod").read_text()
    return "".join("\n" + "\n".join("\t" + ln for ln in m.group(0)[1:].split("\n")) for m in _LIB_MODEL.finditer(text))


def with_models(block, models):
    if block.count(_FONTS) != 1:
        raise ValueError("block has no single (embedded_fonts no) line")
    bare = _BOARD_MODEL.sub("", block)
    return bare.replace(_FONTS, _FONTS + models, 1)


def apply(text, refs, lib_dir):
    blocks = blocks_by_ref(text, set(refs))
    missing = set(refs) - set(blocks)
    if missing:
        raise KeyError(f"footprints not found: {sorted(missing)}")
    changed = []
    for ref in refs:
        old = blocks[ref]
        fpid = re.match(r'\n\t\(footprint "([^"]+)"', old).group(1)
        new = with_models(old, lib_models(lib_dir, fpid))
        if new != old:
            if text.count(old) != 1:
                raise ValueError(f"{ref}: block not unique")
            text = text.replace(old, new)
            changed.append(ref)
    return text, changed


def main():
    pcb = pathlib.Path(sys.argv[1])
    refs = sys.argv[2].split(",") if len(sys.argv) > 2 else REFS
    lib_dir = (pcb.resolve().parent / ".." / "lib" / "footprints").resolve()
    text, changed = apply(pcb.read_text(), refs, lib_dir)
    pcb.write_text(text)
    print(f"model entries set from the library: {len(changed)} blocks changed: {', '.join(changed) or '-'}")


if __name__ == "__main__":
    main()
