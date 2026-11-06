"""Insert footprint blocks (taken from a pcbnew-saved copy) into the original PCB text
after its last footprint, so every existing byte stays as it was.
Usage: python3 insert_fp_blocks.py <original pcb> <pcbnew-saved copy> <out> REF...
"""
import re
import sys

orig, saved, out, refs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4:]
pat = re.compile(r'\n\t\(footprint "[^"]+"\n.*?\n\t\)(?=\n)', re.S)
o = open(orig).read()
s = open(saved).read()
new = [m.group(0) for m in pat.finditer(s)
       if re.search(r'\(property "Reference" "(%s)"' % "|".join(refs), m.group(0))]
assert len(new) == len(refs), (len(new), refs)
assert not any(re.search(r'\(property "Reference" "%s"' % r, o) for r in refs)
end = list(pat.finditer(o))[-1].end()
open(out, "w").write(o[:end] + "".join(new) + o[end:])
print("inserted", refs, "after byte", end)
