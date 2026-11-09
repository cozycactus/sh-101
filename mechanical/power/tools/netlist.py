"""Read a KiCad schematic through kicad-cli: connectivity and component fields."""
import pathlib
import subprocess
import tempfile
import xml.etree.ElementTree as ET

KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"


def _export(path):
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "net.xml"
        subprocess.run(
            [KICAD_CLI, "sch", "export", "netlist", "--format", "kicadxml", "-o", str(out), str(path)],
            check=True, capture_output=True, text=True,
        )
        return ET.parse(out).getroot()


def load(path):
    """Return {(ref, pin_number): net} for connected pins (unconnected-* nets are left out)."""
    root = _export(path)
    nets = {}
    for net in root.find("nets"):
        name = net.get("name")
        if name.startswith("unconnected-"):
            continue
        for node in net.findall("node"):
            nets[(node.get("ref"), node.get("pin"))] = name
    return nets


def components(path):
    """Return {ref: {"value": ..., "MPN": ..., "footprint": ...}}."""
    root = _export(path)
    result = {}
    for comp in root.find("components"):
        fields = {f.get("name"): (f.text or "") for f in comp.findall("fields/field")}
        result[comp.get("ref")] = {
            "value": comp.findtext("value") or "",
            "MPN": fields.get("MPN", ""),
            "footprint": comp.findtext("footprint") or "",
        }
    return result
