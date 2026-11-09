"""Read-only fabrication exports and top/bottom/iso previews for the two Task 8 PCBs.

Run with mechanical/roland-copper/.venv/bin/python. Same CLI settings as
panels/tools/make_outputs.py; layout follows sh101-sw-1u/fab. No ordering/upload.
"""
from pathlib import Path
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT/'panels/tools'))
import make_outputs as panel
LAYERS = 'F.Cu,B.Cu,F.Mask,B.Mask,F.Silkscreen,B.Silkscreen,Edge.Cuts'


def outputs(stem):
    directory = ROOT/stem
    pcb, fab = directory/f'{stem}.kicad_pcb', directory/'fab'
    fab.mkdir(exist_ok=True)
    panel.cli('pcb','export','gerbers','-o',str(fab)+'/', '--layers',LAYERS,'--precision','6',str(pcb))
    panel.cli('pcb','export','drill','-o',str(fab)+'/', '--format','excellon',
              '--drill-origin','absolute','--excellon-zeros-format','decimal',
              '--excellon-oval-format','alternate','--excellon-units','mm',
              '--excellon-separate-th',str(pcb))
    for p in fab.glob('*.gbrjob'): p.unlink()  # match existing tile fab layout
    files = sorted(p for p in fab.iterdir() if p.suffix in {'.gtl','.gbl','.gts','.gbs','.gto','.gbo','.gm1','.drl'})
    with zipfile.ZipFile(fab/f'{stem}-jlcpcb.zip','w',zipfile.ZIP_DEFLATED) as z:
        for p in files: z.write(p,p.name)
    (fab/'README.md').write_text(f'''# {stem} — fabrication files

Generated read-only by `mechanical/power/tools/make_board_outputs.py`.
Nothing ordered or uploaded. User reviews the Gerber viewer before ordering.

| Order parameter | Value |
|---|---|
| Material | FR-4 |
| Layers | 2 |
| Thickness | 1.6 mm |
| Outer copper | 1 oz |
| Finish | HASL lead free |
| Mask / legend / quantity | User choice |

`{stem}-jlcpcb.zip` contains both copper, both mask, both silkscreen,
Edge.Cuts and separate PTH / NPTH Excellon files. No paste stencil needed for bare PCB.
Protel extensions; Gerber X2 with netlist attributes, 4.6 mm coordinates;
Excellon absolute origin, mm, decimal zeros, alternate oval drill mode.
No Gerber job file, matching sh101-sw-1u/fab layout.
This export is not physical hardware or fabrication approval.
''')
    with tempfile.TemporaryDirectory(prefix='sh101-board-renders-') as tmp:
        for view, options in [('top', ['--side','top']),('bottom',['--side','bottom']),
                              ('iso',['--side','top','--rotate','-50,0,15','--perspective'])]:
            raw=Path(tmp)/f'{view}.png'
            panel._render(raw,2400,1500,pcb,*options,*panel.LIGHT_ANGLED)
            panel._studio(raw,directory/f'render_{view}.png')
    for p in list(fab.iterdir())+list(directory.glob('render_*.png')):
        if p.stat().st_size >= 5_000_000: raise RuntimeError(f'File exceeds 5 MB: {p}')
    print('Complete:',stem,flush=True)

if __name__ == '__main__':
    for stem in ('sh101-power','sh101-io-1u'): outputs(stem)
