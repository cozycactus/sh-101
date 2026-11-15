#!/usr/bin/env python3
"""Compare page-9 scan transcript with Rev-A (electrical endpoints, not net labels).

Adapted from ../cmp/compare.py (control-board workflow). This version retains
missing/anonymous bodies, literal duplicate references, source locations, all
connector pins, NCs, unresolved assignments and both directions of connectivity.
No KiCad project is edited. See mapping.json and scan-fixes.md for observations.
"""
import argparse
import hashlib
import itertools
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

def read(p):
    return json.loads(Path(p).read_text())

def dump(p, value):
    Path(p).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')

def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r'(\d+)', s)]

def kref(r):
    m = re.fullmatch(r'(VR|TR|IC|S)(\d+)', r)
    return {'VR': 'RV', 'TR': 'Q', 'IC': 'U', 'S': 'SW'}[m[1]] + m[2] if m else r

def magnitude(text):
    """IEC and decimal spelling, no tolerance/model suffixes folded into value."""
    s = text.strip().replace('µ', 'u').replace('μ', 'u')
    s = re.sub(r'B$', '', s)  # printed trimmer taper, checked separately
    s = re.sub(r'(?<=\d)c$', '', s)  # ceramic mark on original capacitances
    m = re.fullmatch(r'(\d*)([pnumkKM])(\d+)', s)
    if m:
        a, u, b = m.groups(); return float((a or '0')+'.'+b)*{'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3,'K':1e3,'M':1e6}[u]
    m = re.fullmatch(r'(\d*\.?\d+)([pnumkKM]?)', s)
    if not m: return None
    return float(m[1])*{'':1, 'p':1e-12,'n':1e-9,'u':1e-6,'m':1e-3,'k':1e3,'K':1e3,'M':1e6}[m[2]]

def passive_value(r, value, scan=False):
    if r.startswith('C'):
        if scan:
            s = value.replace('BP','').strip()
            if '/' in s:
                a,b=s.split('/',1);return {'magnitude': magnitude(a)*1e-6 if magnitude(a) is not None else None, 'voltage':magnitude(b), 'bipolar':'BP' in value}
            x=magnitude(s)
            return {'magnitude':x*1e-6 if x is not None and not re.search('[pnu]',s) else x, 'voltage':None,'bipolar':'BP' in value}
        t=value.split();return {'magnitude':magnitude(t[0]) if t else None, 'voltage':float(re.search(r'(\d+(?:\.\d+)?)\s*[vV]',value)[1]) if re.search(r'(\d+(?:\.\d+)?)\s*[vV]',value) else None,'bipolar':'BP' in value}
    if r.startswith(('R','RV')):
        return {'magnitude': magnitude(value.split()[0]) if value.split() else None}
    return None

def run(netlist, literal=False):
    data=read(netlist);parts,nets=data['parts'],data['nets']
    pin2net={p:n for n,ps in nets.items() for p in ps}
    assert sum(map(len,nets.values()))==len(pin2net), 'A pin occurs on two KiCad nets'
    mapping=read(HERE/'mapping.json');contacts={int(k):v['pin'] for k,v in mapping['contacts'].items()}
    for p in contacts.values():assert p in pin2net, f'Contact {p} absent from netlist'
    aliases=dict(mapping['aliases'])
    if not literal:
        for a,b in mapping.get('electrical_equivalences',{}).items():
            assert parts[a]['value']==parts[b]['value'], f'Equivalence value changed: {a}/{b}'
            aliases[a]=b
    rails={n:pin2net[contacts[p]] for n,p in mapping['rail_anchor_contacts'].items()}
    def translate(m):
        if m in rails:return ('rail',rails[m])
        if re.fullmatch(r'P\d+',m):return ('fixed',contacts[int(m[1:])])
        r,_,role=m.partition('.')
        if r in ('BENDER','JACK_A','KEYBOARD'):return ('external',m)
        r=aliases.get(r,kref(r))
        if r not in parts:return ('missing',r,role)
        if r.startswith('D') and role in ('A','K'):return ('fixed',f'{r}.{2 if role=="A" else 1}')
        if r.startswith('Q') and role in ('E','C','B'):return ('fixed',f'{r}.{dict(E=1,C=2,B=3)[role]}')
        if r.startswith('U') and role.isdigit():return ('fixed',f'{r}.{role}')
        if r.startswith('RV') and role=='W':return ('fixed',f'{r}.2')
        return ('amb',r,role or '_')
    raw=[];scanparts={};unclear=[]
    for f in sorted((HERE/'scan').glob('region_S*.json')):
        d=read(f);region=f.stem[-2:]
        for ui,u in enumerate(d['unclear'],1):unclear.append({'id':f'{region}.{ui}',**u})
        for pi,p in enumerate(d['parts']):
            r=p['ref']
            if re.fullmatch(r'P\d+',r):continue
            ident=mapping['part_ids'].get(f'{region}:{pi}',r)
            if not ident:raise ValueError(f'Unidentified physical body {region}:{pi}')
            if ident in scanparts:
                assert ident=='IC12',f'Unexpected duplicate part {ident}'
                scanparts[ident]['sources'].append(f'{region}:parts/{pi}');continue
            scanparts[ident]={**p,'id':ident,'kicad_ref':aliases.get(ident,kref(ident)),'sources':[f'{region}:parts/{pi}']}
            if ident=='C19_LEFT':scanparts['C19_RIGHT']={**scanparts[ident],'id':'C19_RIGHT','kicad_ref':'C1919'}
        for ni,n in enumerate(d['nets']):
            if n.get('variant')=='FIG-A':continue  # no such branch inside synth contour; recorded in review
            ms=list(n['pins']);key=f'{region}:{ni}'
            for old,new in mapping['member_replacements'].get(key,{}).items():
                ms=[x for m in ms for x in (new if m==old else [m])]
            ms+=mapping['supplemental_members'].get(key,[])
            if n.get('name') in rails:ms.append(n['name'])
            raw.append({'id':key,'pins':set(ms),'names':{n['name']} if n.get('name') else set(),'uncertain':bool(n.get('uncertain')),'notes':[n.get('note','')],'nc':n.get('name')=='NC'})
    # Merge explicit terminals/contacts/rails and identical overlap records.
    # Neither missing nor unnumbered two-terminal parts, nor external TEXT, join groups.
    parent=list(range(len(raw)))
    def find(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    owner={};signatures={}
    for i,n in enumerate(raw):
        if n['nc']:continue
        sig=tuple(sorted(n['pins']))
        if sig in signatures:parent[find(i)]=find(signatures[sig])
        else:signatures[sig]=i
        for m in n['pins']:
            t=translate(m)
            merge=t[0] in ('fixed','rail') or (t[0]=='missing' and t[2])
            if not merge:continue
            if m in owner:parent[find(i)]=find(owner[m])
            else:owner[m]=i
    groups={}
    for i,n in enumerate(raw):
        g=groups.setdefault(find(i),{'pins':set(),'names':set(),'uncertain':False,'sources':[],'notes':[],'nc':n['nc']})
        g['pins']|=n['pins'];g['names']|=n['names'];g['uncertain']|=n['uncertain'];g['sources'].append(n['id']);g['notes']+=n['notes']
    gs=list(groups.values())
    # Fixed anchors are counted, but not overwritten by a majority vote.
    anchors=[];amb=defaultdict(set)
    for gi,g in enumerate(gs):
        a=Counter()
        for m in g['pins']:
            t=translate(m)
            if t[0]=='fixed' and t[1] in pin2net:a[pin2net[t[1]]]+=1
            elif t[0]=='rail':a[t[1]]+=100  # semantic rail anchored to an original contact
            elif t[0]=='amb':amb[t[1]].add((gi,t[2]))
        anchors.append(a)
    assignments={};ambiguous=[]
    # Exhaustive injection for passive terminal roles (2 or 3); iteration resolves
    # chains whose neighbour first needed a passive assignment. Only equal-score
    # choices leading to the same net are electrically unambiguous.
    for iteration in range(30):
        previous=dict(assignments);changes=0
        for r, uses_set in sorted(amb.items(),key=lambda x:natural(x[0])):
            uses=sorted(uses_set);ps=sorted({p.split('.',1)[1] for p in pin2net if p.startswith(r+'.') and not p.endswith('.MP')},key=natural)
            if r.startswith('RV'):ps=[p for p in ps if p!='2']
            if len(uses)>len(ps):continue
            candidates=[]
            for perm in itertools.permutations(ps,len(uses)):
                score=0
                for (gi,role),p in zip(uses,perm):
                    target=pin2net[f'{r}.{p}'];known=anchors[gi].copy()
                    for (rr,gg,ro),pp in assignments.items():
                        if gg==gi and rr!=r:known[pin2net[f'{rr}.{pp}']]+=1
                    score+=known[target]
                candidates.append((score,perm))
            best=max((s for s,_ in candidates),default=0);opts=[ps for s,ps in candidates if s==best]
            if not opts:continue
            for ui,(gi,role) in enumerate(uses):
                choices={o[ui] for o in opts};ns={pin2net[f'{r}.{p}'] for p in choices}
                if len(ns)==1:assignments[(r,gi,role)]=sorted(choices,key=natural)[0]
                elif (r,gi,role) in assignments:del assignments[(r,gi,role)]
        if assignments==previous:break
    # Report exact assignments and unresolved cardinality/ties, never silent fallback.
    for r,uses in sorted(amb.items()):
        for gi,role in sorted(uses):
            if (r,gi,role) not in assignments:ambiguous.append({'ref':r,'group':gi,'role':role,'reason':'unresolved injection or too many source terminals'})
    records=[];kgroups=defaultdict(set);seen=set();pin_groups=defaultdict(set)
    for gi,g in enumerate(gs):
        kn=defaultdict(list);missing=[];unresolved=[];translated=[]
        for m in sorted(g['pins']):
            t=translate(m);pin=None
            if t[0]=='fixed':pin=t[1]
            elif t[0]=='amb':
                p=assignments.get((t[1],gi,t[2]));pin=f'{t[1]}.{p}' if p else None
                if not p:unresolved.append(m)
            elif t[0]=='missing':missing.append(m)
            if pin:
                n=pin2net.get(pin)
                if n is None:unresolved.append(m)
                else:kn[n].append({'scan':m,'pin':pin});seen.add(pin);pin_groups[pin].add(gi);translated.append(pin)
        if g['nc']:
            status='nc_match' if translated and all(pin2net[p].startswith('unconnected-') for p in translated) else 'nc_mismatch'
        elif len(kn)>1:status='split'
        elif not kn:status='unmatched'
        elif missing or unresolved:status='partial'
        elif len(set(translated))<2:status='single_endpoint'
        else:status='matched'
        rec={'id':f'G{gi+1:03d}','status':status,'scan':sorted(g['pins']),'names':sorted(g['names']),'sources':g['sources'],'uncertain':g['uncertain'],'missing':missing,'unresolved':unresolved,'kicad':dict(kn),'notes':g['notes']}
        records.append(rec)
        for n in kn:kgroups[n].add(gi)
    merged=[]
    for n,gis in sorted(kgroups.items()):
        if len(gis)>1 and not n.startswith('unconnected-'):
            merged.append({'kicad':n,'pins':nets[n],'groups':[records[i]['id'] for i in sorted(gis)],'source_uncertain':any(gs[i]['uncertain'] for i in gis),'independent_connections':len(gis)-1})
    # A single KiCad terminal cannot represent two distinct source nodes.
    collisions=[{'pin':p,'groups':[records[i]['id'] for i in sorted(gis)]} for p,gis in pin_groups.items() if len(gis)>1]
    values=[]
    for ident,p in sorted(scanparts.items(),key=lambda x:natural(x[0])):
        r=p['kicad_ref'];v=p.get('value','');rec={'id':ident,'scan_ref':p['ref'],'kicad_ref':r,'scan':v,'kicad':parts.get(r,{}).get('value'),'sources':p['sources']}
        if not v:rec['status']='not_printed'
        elif r not in parts:rec['status']='missing_part'
        elif r.startswith(('R','C')) and not r.startswith('Q'):
            a,b=passive_value(r,v,True),passive_value(r,parts[r]['value']);rec.update(scan_normalized=a,kicad_normalized=b)
            if not a or a['magnitude'] is None or b['magnitude'] is None:rec['status']='unspecified'
            else:
                fields=[k for k in a if a[k] is not None]
                rec['status']='equal' if all(b.get(k) is not None and (math.isclose(a[k],b[k],rel_tol=1e-8) if isinstance(a[k],(int,float)) else a[k]==b[k]) for k in fields) else 'different'
        else:
            rec['status']='equal' if re.sub(r'\s+','',v)==re.sub(r'\s+','',str(rec['kicad'])) else 'type_review'
        values.append(rec)
    scan_k={p['kicad_ref'] for p in scanparts.values()}
    extra=sorted(set(parts)-scan_k,key=natural)
    missing=sorted(scan_k-set(parts),key=natural)
    unseen=[{'pin':p,'net':n} for n,ps in nets.items() for p in ps if p not in seen and not n.startswith('unconnected-') and not p.endswith('.MP')]
    untouched=[{'net':n,'pins':ps} for n,ps in nets.items() if not set(ps)&seen and not n.startswith('unconnected-')]
    report={'schema':2,'netlist':str(netlist),'method':'endpoint equivalence; no net-name equality; exhaustive passive pin injections; no arbitrary tie resolution','inputs':{str(f.relative_to(ROOT)):hashlib.sha256(f.read_bytes()).hexdigest() for f in [netlist,HERE/'mapping.json',*sorted((HERE/'scan').glob('region_S*.json'))]},'summary':{'kicad_parts':len(parts),'kicad_nets':len(nets),'regional_scan_groups':len(raw),'scan_groups':len(records),'group_status':dict(Counter(r['status'] for r in records)),'extra_connection_nets':len(merged),'extra_independent_connections':sum(r['independent_connections'] for r in merged),'extra_connections_source_uncertain':sum(r['source_uncertain'] for r in merged),'values':dict(Counter(v['status'] for v in values)),'missing_parts':len(missing),'extra_parts':len(extra),'unresolved_pin_roles':len(ambiguous),'endpoint_collisions':len(collisions)},'groups':records,'split':[r for r in records if r['status']=='split'],'merged':merged,'unmatched_scan':[r for r in records if r['status']=='unmatched'],'missing_parts':missing,'extra_parts':extra,'values':values,'unresolved_assignments':ambiguous,'endpoint_collisions':collisions,'kicad_pins_not_in_scan':unseen,'kicad_nets_not_in_scan':untouched,'contacts':mapping['contacts'],'unclear':unclear}
    if (HERE/'review.json').exists():
        review=read(HERE/'review.json');report['review']=review
        report['summary']['review_categories']=dict(Counter(x['category'] for x in review['findings']))
        for g in records:
            g['review_ids']=[f['id'] for f in review['findings'] if set(f['sources']) & set(g['sources'])]
        for v in values:
            v['review_ids']=[f['id'] for f in review['findings'] if v['kicad_ref'] in f['refs']]
            if v['id'] in review['type_label_non_differences']:
                v['type_label_note']=review['type_label_non_differences'][v['id']]
        for m in merged:
            ids={fid for g in records if g['id'] in m['groups'] for fid in g['review_ids']}
            m['review_ids']=sorted(ids)
            m['status']='unresolved_source' if ids & {'D02','D03'} else 'confirmed_terminal_difference'
        report['summary']['extra_connections_confirmed']=sum(m['independent_connections'] for m in merged if m['status']=='confirmed_terminal_difference')
        report['summary']['extra_connections_unresolved']=sum(m['independent_connections'] for m in merged if m['status']=='unresolved_source')
    numeric=[v for v in values if v['kicad_ref'].startswith(('R','C')) and v['scan']]
    report['summary']['printed_numeric_values']=dict(Counter(v['status'] for v in numeric))
    tolerances=[]
    for p in scanparts.values():
        note=p.get('note','');r=p['kicad_ref']
        if not r.startswith('R'):continue
        expected=next((v for c,v in [('■',0.1),('▲',0.5),('●',1)] if c+':' in note),None)
        if expected is None:continue
        found=re.search(r'(\d+(?:\.\d+)?)%',parts.get(r,{}).get('value',''))
        actual=float(found[1]) if found else None
        tolerances.append({'id':p['id'],'expected_percent':expected,'kicad_percent':actual,'equal':actual==expected,'metal_film':'MF' in parts.get(r,{}).get('value','')})
    report['marked_resistor_tolerances']=tolerances
    report['summary']['marked_resistor_tolerances_equal']=sum(t['equal'] and t['metal_film'] for t in tolerances)
    report['summary']['marked_resistor_tolerances_total']=len(tolerances)
    for f in [HERE/'compare.py',HERE/'review.json']:
        if f.exists():report['inputs'][str(f.relative_to(ROOT))]=hashlib.sha256(f.read_bytes()).hexdigest()
    return report

if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--netlist',type=Path,default=HERE/'cmp/synth.json');ap.add_argument('--output',type=Path,default=HERE/'cmp/diff.json');ap.add_argument('--literal-references',action='store_true');a=ap.parse_args();result=run(a.netlist.resolve(),literal=a.literal_references);dump(a.output,result);print(json.dumps(result['summary'],ensure_ascii=False,indent=2))
