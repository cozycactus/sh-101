"""Task 8: add a NEW scene to SH-101-panel-1u-assembly.blend, save NEW assembly.

Usage: Blender -b INPUT --python mechanical/blender/add_power_io.py --
       [--work DIR] [--samples 32] [--percent 40] [--no-render]

Read add_panel_1u.py coordinate notes before changing these transforms. The old
scene is panel-flat, NOT cable_geometry.world's upright case frame. In mm:
  scene.x = world.X - 264.19
  scene.y = cos(20)*world.Y + sin(20)*(world.Z-y0) - 89.740
  scene.z = -sin(20)*world.Y + cos(20)*(world.Z-y0) + 23.650
where y0 = geometry.dimensions_mm.y0_panel_plane_at_s0 (59.972).
Equivalently scene.y=s-89.740, scene.z=23.650-d. Geometry is kept in
this existing scene frame; in the physical world the panels/boards tilt 20 deg.
KiCad GLB x=x_pcb, y=-y_pcb, z=core height (metres). Board F plane is
z=1.6 mm. The power-board F plane is placed per cable_geometry.world at
ply_t+7.6 mm: a 6 mm spacer (Bivar 905-6MM) under the 1.6 mm board.
I/O panel placement and standoff use panel_map. d=0 is the panel REAR, so the
I/O F plane is 13.5 mm behind z=23.65 (15.1 mm from the face), as in
cable_geometry.world; the jack mounting face then touches the panel rear.

The I/O panel stands at the left end of the 1U row and the button tile follows it
at 55HP (user decision 16 Dec 2026); the 21HP blank panel closes the right end
of the row and is added here. All edges come from params.panels_1u of
mechanical/case/out/geometry.json. The two tile cables of scene 07 pass between
the I/O board and the synth: their distance to the I/O parts is checked (>= 2 mm).

KiCad has no model of the CLIFF FC681375V jacks (J_* on the I/O board): they are
built here from the drawing in mechanical/datasheets/cliff-fc681375v, because
without them the panel shows eight empty holes. LED lenses D36, D37 are lowered
(KiCad's model ends 12.7 mm above the board, WP113IDT at 7-8 mm) and get their
PLP2-125 light-pipe domes. 3U holes RAIL1 and RAIL6 stay empty on purpose: the bar
is not tapped there (add_panel.untapped_rail_refs).

All ten cables and every listed wire pair are drawn. Mini-PV housings and
wires are illustrative, with nominal 2.54 mm header-body / 13.85 mm housing
depths. Ends attach to the modelled housing exit face (or solder pad), not
to stored route_mm's envelope. Header anchors are checked independently:
board-placement matrix vs cable_geometry.world; actual spline ends vs exit
faces. These checks do not certify physical seating, bend radius or clearance.
The input .blend and the other scripts are not modified; in the NEW file scene 07
shares the lowered LEDs and the duller black panel masks with scene 09. Rear
render excludes the copied front/control/rail collections to expose cables.
GLB files, preview PNGs and verification JSON live only in --work.
"""
import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path
import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT/'mechanical/power/tools'))
import cable_geometry as cg

MM=.001
G=json.loads((ROOT/'mechanical/case/out/geometry.json').read_text())
PM=json.loads((ROOT/'sh101-io-1u/panel_map.json').read_text())
CABLES=json.loads((ROOT/'mechanical/power/cables.json').read_text())
T=math.radians(G['params']['tilt_deg']); C,S=math.cos(T),math.sin(T)
IO_EDGE=G['params']['panels_1u'][0][0]   # left edge of the I/O panel from the 3U panel's left edge
BLANK_EDGE=G['params']['panels_1u'][2][0]   # and of the blank 21HP panel at the right end
Y0=G['dimensions_mm']['y0_panel_plane_at_s0']
W=Matrix(((1,0,0,-264.19*MM),(0,C,S,(-S*Y0-89.74)*MM),
          (0,-S,C,(23.65-C*Y0)*MM),(0,0,0,1)))
CLI='/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli'
MODELS='/Applications/KiCad/KiCad.app/Contents/SharedSupport/3dmodels'


def point(world): return W @ (Vector(world)*MM)


def mat(name,color,metal=0):
    m=bpy.data.materials.new(name); m.diffuse_color=(*color,1);m.use_nodes=True
    b=m.node_tree.nodes.get('Principled BSDF'); b.inputs['Base Color'].default_value=(*color,1)
    b.inputs['Metallic'].default_value=metal;b.inputs['Roughness'].default_value=.4
    return m


def link(o,col):
    for c in list(o.users_collection):c.objects.unlink(o)
    col.objects.link(o)


def cylinder(name,centre,r,depth,material,col,axis=Vector((0,0,1))):
    bpy.ops.mesh.primitive_cylinder_add(vertices=32,radius=r*MM,depth=depth*MM,location=centre)
    o=bpy.context.object;o.name=name;o.rotation_euler=axis.to_track_quat('Z','Y').to_euler()
    o.data.materials.append(material);link(o,col);return o


def board_matrix(board):
    # Compute independently from world(): source PCB coordinates to panel-flat scene.
    if board=='io':
        dx=IO_EDGE+PM['panel_offset'][0]-60-264.19
        sy=G['params']['panel_1u'][1]+60-PM['panel_offset'][1]-89.74
        z=23.65-PM['panel_rear_to_board_f']-1.6
        return Matrix.Translation(Vector((dx,sy,z))*MM)
    if board=='rev-a':
        # Existing add_panel_1u.py registration; GLB handedness reversed on synth.
        return Matrix(((1,0,0,-272.99*MM),(0,-1,0,-188.73*MM),
                       (0,0,-1,1.55*MM),(0,0,0,1)))
    # Horizontal power board, core F plane at the assumed 18 mm height.
    return W @ Matrix(((1,0,0,(G['power_zone']['v0']-60)*MM),
                       (0,1,0,(G['power_zone']['x1']+60)*MM),
                       (0,0,1,(G['params']['ply_t']+6)*MM),(0,0,0,1)))


def mesh_object(name,verts,faces,material,col):
    me=bpy.data.meshes.new(name);me.from_pydata([Vector(v)*MM for v in verts],[],faces);me.update();me.materials.append(material)
    o=bpy.data.objects.new(name,me);col.objects.link(o);return o


def lathe(name,profile,material,col,seg=96):
    """Solid of revolution about z; profile is a closed (r, z) polygon in mm."""
    n=len(profile);verts=[(r*math.cos(2*math.pi*i/seg),r*math.sin(2*math.pi*i/seg),z) for i in range(seg) for r,z in profile]
    faces=[(i*n+k,(i+1)%seg*n+k,(i+1)%seg*n+(k+1)%n,i*n+(k+1)%n) for i in range(seg) for k in range(n)]
    return mesh_object(name,verts,faces,material,col)


def prism(name,poly,z0,z1,material,col):
    n=len(poly);verts=[(x,y,z) for z in (z0,z1) for x,y in poly]
    faces=[tuple(range(n))[::-1],tuple(range(n,2*n))]+[(i,(i+1)%n,n+(i+1)%n,n+i) for i in range(n)]
    return mesh_object(name,verts,faces,material,col)


def subtract(o,tool):
    tool.hide_render=True;tool.parent=o
    m=o.modifiers.new('cut','BOOLEAN');m.object=tool;m.operation='DIFFERENCE';m.solver='EXACT'


def jack(ref,placement,col,plastic,nickel,contact):
    """CLIFF FC681375V, drawing ISS.5 09/2022. z=0 panel rear, 1.6 face, -13.5 board F plane."""
    body=prism(f'09 | {ref} body',[(-5,-3.3),(-3.8,-4.5),(5.5,-4.5),(5.5,4.5),(-3.8,4.5),(-5,3.3)],-13.5,0,plastic,col)
    subtract(body,lathe(f'09 | {ref} bore cut',[(.0001,-6),(1.8,-6),(1.8,.2),(.0001,.2)],plastic,col,48))
    # M8 x 0.75 thread 4.5 long around the 3.6 mm bore.
    turns=[p for i in range(6) for p in ((3.62,i*.75+.375),(4,i*.75+.75))]
    thread=lathe(f'09 | {ref} thread',[(1.8,-3),(4,-.01)]+turns[:-1]+[(3.7,4.5),(2.15,4.5),(1.8,4.15)],plastic,col)
    # Ring nut 10 mm, 2.0 thick, two 1.0 mm driver slots.
    nut=lathe(f'09 | {ref} ring nut',[(3.9,1.6),(5,1.6),(5,3.35),(4.75,3.6),(4.1,3.6),(3.9,3.4)],nickel,col)
    for x in (-4.5,4.5):
        subtract(nut,prism(f'09 | {ref} slot cut',[(x-.8,-.5),(x+.8,-.5),(x+.8,.5),(x-.8,.5)],2.6,3.9,plastic,col))
    tip=lathe(f'09 | {ref} contact sleeve',[(1.75,-2.9),(1.8,-2.9),(1.8,1.2),(1.75,1.2)],contact,col)
    for o in (body,thread,nut,tip):o.matrix_world=placement


def front_parts(scene,col,panelmatrix,blankmatrix):
    """Jacks, screws and LEDs that the KiCad GLBs lack or draw wrong. Counts are asserted."""
    plastic=mat('09 | jack black nylon',(.012,.012,.013));contact=mat('09 | jack contact',(.75,.72,.65),1)
    nickel=mat('09 | jack nickel nut',(.72,.7,.66),1);nickel.node_tree.nodes['Principled BSDF'].inputs['Roughness'].default_value=.25
    jacks=[(ref,c) for ref,c in PM['controls'].items() if c['kind']=='jack']
    for ref,c in jacks:
        jack(ref,panelmatrix@Matrix.Translation(Vector((c['x'],-c['y'],0))*MM),col,plastic,nickel,contact)
    # Black ISO 7380 M3 heads: the same mesh as on the 3U panel.
    head=bpy.data.objects['07 | M3 pan head RAIL2'];box=[head.matrix_world@Vector(v) for v in head.bound_box]
    mid=Vector(((min(v.x for v in box)+max(v.x for v in box))/2,(min(v.y for v in box)+max(v.y for v in box))/2,0))
    holes=[(matrix,*h) for panel,matrix in (('io',panelmatrix),('blank',blankmatrix))
           for h in json.loads((ROOT/f'panels/sh101-panel-{panel}/panel.json').read_text())['holes']]
    for matrix,x,y,_,name in holes:
        o=head.copy();col.objects.link(o);o.name='09 | M3 button head '+name
        at=matrix@Vector((x*MM,-y*MM,0));o.matrix_world=Matrix.Translation(Vector((at.x-mid.x,at.y-mid.y,0)))@head.matrix_world
    leds=[o for o in scene.objects if o.type=='MESH' and o.data.name.startswith('LED_Rectangular')]
    if (len(jacks),len(holes),len(leds))!=(8,7+4,2):raise RuntimeError(f'jacks, screws, LEDs: {len(jacks)}, {len(holes)}, {len(leds)}')
    for o in leds:
        m=o.matrix_world.copy();m.translation.z-=5.2*MM;o.matrix_world=m
    lit=mat('09 | PLP2-125 dome, lit',(.75,.02,.01));b=lit.node_tree.nodes['Principled BSDF']
    b.inputs['Emission Color'].default_value=(1,.03,.01,1);b.inputs['Emission Strength'].default_value=2.5
    dome=[(.0001,0)]+[(1.65*math.cos(i*math.pi/16),.8*math.sin(i*math.pi/16)) for i in range(8)]+[(.0001,.8)]
    pipes=[o for o in json.loads((ROOT/'panels/sh101-panel-3u/panel.json').read_text())['openings'] if o['ref'] in ('D36','D37')]
    if len(pipes)!=2:raise RuntimeError('3U light-pipe openings D36, D37 not found')
    for o in pipes:
        # In the 3U hardware collection, which the rear view leaves out together with the panel.
        lathe(f'09 | {o["ref"]} light pipe dome',dome,lit,head.users_collection[0],48).matrix_world=Matrix.Translation(
            Vector((o['cx']-36.9-264.19,204.87-o['cy'],25.24))*MM)
    # Dull black mask on all the panels, so that the softboxes do not turn it grey.
    for o in scene.objects:
        if o.type!='MESH' or '_soldermask' not in o.data.name or 'panel-' not in o.data.name:continue
        for m in o.data.materials:
            b=m and m.node_tree.nodes.get('Principled BSDF')
            if b and max(b.inputs['Base Color'].default_value[:3])<.02:
                b.inputs['Specular IOR Level'].default_value=.2;b.inputs['Roughness'].default_value=.5


def export_import(pcb,out,col,transform):
    subprocess.run([CLI,'pcb','export','glb','-D',f'KICAD9_3DMODEL_DIR={MODELS}',
                    '-D',f'KICAD10_3DMODEL_DIR={MODELS}','-f','--include-silkscreen',
                    '--include-soldermask','-o',str(out),str(pcb)],check=True,stdout=subprocess.DEVNULL)
    before=set(bpy.data.objects);bpy.ops.import_scene.gltf(filepath=str(out))
    objects=set(bpy.data.objects)-before
    root=bpy.data.objects.new(out.stem+' placement',None);col.objects.link(root);root.matrix_world=transform
    for o in objects:
        link(o,col)
        if o.parent is None:o.parent=root
    bpy.context.view_layer.update()
    return objects


def wire(name,a,b,index,col,material):
    cu=bpy.data.curves.new(name,'CURVE');cu.dimensions='3D';cu.bevel_depth=.4*MM;cu.bevel_resolution=3
    sp=cu.splines.new('BEZIER');sp.bezier_points.add(3)
    # Rearward service bow, not a validated loom routing/length model.
    bow=Vector((0,0,(-18-index*1.2)*MM))
    for p,v in zip(sp.bezier_points,[a,a.lerp(b,.32)+bow,a.lerp(b,.68)+bow,b]):
        p.co=v;p.handle_left_type='AUTO';p.handle_right_type='AUTO'
    ob=bpy.data.objects.new(name,cu);col.objects.link(ob);cu.materials.append(material)
    return sp


def tile_cable_clearance(col):
    """Smallest distance (mm) from the tile cables of scene 07 to the meshes of the I/O board, its panel and plugs."""
    bpy.context.view_layer.update();dg=bpy.context.evaluated_depsgraph_get()
    def tree(objects):
        verts,faces=[],[]
        for o in objects:
            e=o.evaluated_get(dg);me=e.to_mesh();me.calc_loop_triangles();n=len(verts)
            verts+=[o.matrix_world@v.co for v in me.vertices];faces+=[[n+i for i in f.vertices] for f in me.loop_triangles];e.to_mesh_clear()
        return BVHTree.FromPolygons(verts,faces),verts
    def io_part(o):
        root=o
        while root.parent:root=root.parent
        return root.name.startswith(('io placement','panel-io placement')) or ' J_' in o.name or 'standoff 13' in o.name or (
            'socket' in o.name and o.matrix_world.translation.y/MM+89.74<45)
    cables=[o for o in bpy.data.collections['07 | 1U cables (illustrative)'].objects if o.type in ('CURVE','MESH')]
    parts=[o for o in col.objects if o.type=='MESH' and not o.hide_render and io_part(o)]
    if len(cables)!=20 or len(parts)<100:raise RuntimeError(f'tile cables {len(cables)}, I/O parts {len(parts)}')
    (ct,cv),(pt,pv)=tree(cables),tree(parts)
    if ct.overlap(pt):return 0.0
    return min(min(pt.find_nearest(v)[3] for v in cv),min(ct.find_nearest(v)[3] for v in pv))/MM


def camera(scene,col,name,loc,target):
    d=bpy.data.cameras.new(name);d.type='ORTHO';d.ortho_scale=.66;d.clip_start=.001
    o=bpy.data.objects.new(name,d);col.objects.link(o);o.location=loc
    o.rotation_euler=(Vector(target)-o.location).to_track_quat('-Z','Y').to_euler();return o


def parents(obj):
    while obj.parent:
        obj=obj.parent
        yield obj


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--work',type=Path);ap.add_argument('--samples',type=int,default=96)
    ap.add_argument('--percent',type=int,default=100);ap.add_argument('--no-render',action='store_true')
    opt=ap.parse_args(sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else [])
    work=opt.work or Path(tempfile.mkdtemp(prefix='sh101-power-io-'));work.mkdir(parents=True,exist_ok=True)
    source=bpy.data.scenes['07 | Front panel 3U'];scene=source.copy();scene.name='09 | Power and I-O assembly'
    scene.use_fake_user=True                # a copied scene has no users; without this it is left out of the saved .blend
    for window in bpy.context.window_manager.windows:window.scene=scene
    col=bpy.data.collections.new('09 | Power I-O additions');scene.collection.children.link(col)
    black=mat('09 | housing black',(.018,.022,.028));silver=mat('09 | hardware',(.45,.48,.5),.8)
    colors=[mat('09 | wire '+str(i),c) for i,c in enumerate([(0.65,.06,.03),(.03,.17,.55),(.1,.38,.07),(.5,.23,.02),(.33,.06,.4)])]
    for board in ['power','io']:
        export_import(ROOT/cg.BOARDS[board],work/f'{board}.glb',col,board_matrix(board))
    panelmatrix,blankmatrix=(Matrix.Translation(Vector((edge-264.19,G['params']['panel_1u'][1]-89.74,23.65))*MM)
                             for edge in (IO_EDGE,BLANK_EDGE))
    panel_objects=export_import(ROOT/'panels/sh101-panel-io/sh101-panel-io.kicad_pcb',work/'panel-io.glb',col,panelmatrix)
    panel_objects|=export_import(ROOT/'panels/sh101-panel-blank/sh101-panel-blank.kicad_pcb',work/'panel-blank.glb',col,blankmatrix)
    # Same look as the other panels: black mask, white silk, bare aluminium core.
    panel_look={'soldermask':mat('09 | panel black mask',(.012,.012,.014)),'silk':mat('09 | panel white silk',(.85,.85,.85)),
                'pcb':mat('09 | panel aluminium',(.8,.81,.82),.9)}
    for o in panel_objects:
        if o.type!='MESH':continue
        hit=next((m for k,m in panel_look.items() if k in (o.name+' '+o.data.name).lower()),None)
        if hit:
            for i,m in enumerate(o.data.materials):
                # KiCad's green bottom mask does not exist on the aluminium panel: bare back.
                c=m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value
                back=hit==panel_look['soldermask'] and .2126*c[0]+.7152*c[1]+.0722*c[2]>=.05
                o.data.materials[i]=panel_look['pcb'] if back else hit
    # Copy every mesh of the 6 mm bore Kilo tune knob, including its white line.
    # GLB model data names retain the STEP stem. Never select a slider-cap mesh.
    knobs=[o for o in source.objects if o.type=='MESH' and
           any('Kilo_OEJL-50-4-7' in n or 'KNOB_RV9' in n for n in [o.name,o.data.name]+[p.name for p in parents(o)])]
    if not knobs:raise RuntimeError('3U Kilo tune knob mesh missing; refusing a substitute')
    corners=[o.matrix_world@Vector(v) for o in knobs for v in o.bound_box]
    origin=Vector(((min(v.x for v in corners)+max(v.x for v in corners))/2,
                   (min(v.y for v in corners)+max(v.y for v in corners))/2,min(v.z for v in corners)))
    for ref,c in PM['controls'].items():
        if c['kind']!='pot':continue
        # Knob underside above the panel face, README and test_knob_height_window:
        # VOLUME (30 mm shaft) bottoms in the bore at about 2.0 mm, PORTAMENTO (25 mm) 0.7 mm.
        seat=PM['panel_face_from_board_f']+(0.7 if ref=='RV_PORT1' else 2.0)
        loc=board_matrix('io')@Vector(((c['x']-PM['panel_offset'][0]+60)*MM,
                                      -(c['y']-PM['panel_offset'][1]+60)*MM,(1.6+seat)*MM))
        for original in knobs:
            o=original.copy();o.data=original.data;col.objects.link(o)
            o.parent=None;o.matrix_world=original.matrix_world.copy()
            o.location+=loc-origin;o.name='09 | '+ref+' '+original.name
    st=PM['standoff'];axis=Vector((0,0,1))
    # panel_map's standoff x, y are already panel coordinates; the board offset does not apply.
    stpos=panelmatrix@Vector((st['x']*MM,-st['y']*MM,-6.75*MM))
    cylinder('09 | M3 standoff 13 mm + washer 0.5 mm',stpos,2.5,13.5,silver,col)
    front_parts(scene,col,panelmatrix,blankmatrix)
    # Floor supports: x/y follow actual power board hole positions.
    for x,y in [(66,66),(174,66),(66,134),(174,134)]:
        p=point(cg.world('power',[x,y]));normal=W.to_3x3()@Vector((0,0,1))
        cylinder('09 | assumed F-plane 6 mm support (core seat 4.4)',p-normal*3.8*MM,3,4.4,silver,col,normal)
    gaps=[];alignment=[];counts=[]
    for ci,c in enumerate(CABLES):
        ends=[]
        for side in ['from','to']:
            board,ref=c[side+'_board'],c[side+'_ref'];pins=[pair[0 if side=='from' else 1] for pair in c['pairs']]
            anchors=[]
            for pin in pins:
                xy=cg.endpoint(c,side)['pin1_xy'] if board=='case' else cg.pad_xy(board,ref,pin)
                anchor=point(cg.world(board,xy))
                if board!='case':
                    independent=board_matrix(board)@Vector((xy[0]*MM,-xy[1]*MM,1.6*MM))
                    alignment.append((anchor-independent).length/MM)
                anchors.append(anchor)
            if board=='case':
                normal=W.to_3x3()@Vector((0,-1,0))
                cylinder('09 | DC jack solder body',anchors[0]-normal*3*MM,6,6,black,col,normal)
            elif c[side+'_housing']:
                fp=cg.footprints(board)[ref]
                # Footprint side from source text, not cable direction.
                normal=board_matrix(board).to_3x3()@Vector((0,0,-1 if fp.layer == 'B.Cu' else 1))
                if fp.layer=='B.Cu':anchors=[a+normal*1.6*MM for a in anchors]
            else:normal=Vector((0,0,0))
            exits=[]
            for i,a in enumerate(anchors):
                if c[side+'_housing']:
                    # Individual socket segments reveal occupied vs unused pins.
                    socket=cylinder(f'09 | {ci} {side} {pins[i]} socket',a+normal*(2.54+13.85/2)*MM,
                             1.2,13.85,black,col,normal)
                    exit=a+normal*(2.54+13.85)*MM
                    bpy.context.view_layer.update()
                    actual_face=socket.matrix_world@Vector((0,0,13.85/2*MM))
                    gaps.append((actual_face-exit).length/MM)
                else:exit=a
                exits.append(exit)
            ends.append(exits)
        for wi,(a,b) in enumerate(zip(*ends)):
            sp=wire(f'09 | {ci+1:02} {c["name"]} {c["pairs"][wi]}',a,b,ci,col,colors[ci%len(colors)])
            gaps += [(sp.bezier_points[0].co-a).length/MM,(sp.bezier_points[-1].co-b).length/MM]
        counts.append({'name':c['name'],'wires':len(c['pairs'])})
    largest=max(gaps+alignment)
    print(f'LARGEST CABLE-END GAP: {largest:.6f} mm; wire gap {max(gaps):.6f}; pad registration {max(alignment):.6f}',flush=True)
    if largest>.05:raise RuntimeError('Cable attachment/frame check > 0.05 mm')
    tile_gap=tile_cable_clearance(col)
    print(f'TILE CABLES TO I/O PARTS: {tile_gap:.2f} mm, required >= 2',flush=True)
    if tile_gap<2:raise RuntimeError('Tile cables closer than 2 mm to the I/O board')
    (work/'verification.json').write_text(json.dumps({'largest_gap_mm':largest,'wire_gap_mm':max(gaps),
        'pad_registration_gap_mm':max(alignment),'tile_cables_to_io_mm':tile_gap,'cables':counts,'power_spacer_mm':6},indent=2))
    scene['description']=__doc__;scene['largest_cable_end_gap_mm']=largest
    scene.render.engine='CYCLES';scene.cycles.device='CPU';scene.cycles.samples=opt.samples;scene.cycles.use_denoising=True
    scene.render.resolution_x=2400;scene.render.resolution_y=1500;scene.render.resolution_percentage=opt.percent
    scene.render.image_settings.file_format='PNG';scene.render.image_settings.color_mode='RGB';scene.render.image_settings.compression=100
    scene.world=source.world.copy() if source.world else bpy.data.worlds.new('09 | World')
    scene.world.use_nodes=True;scene.world.node_tree.nodes['Background'].inputs[0].default_value=(.28,.28,.28,1)
    scene.world.node_tree.nodes['Background'].inputs[1].default_value=.5
    # Scene 07 keeps its own softboxes in the front view; these only open the shadows.
    for loc,power,size in [((-.45,.25,.6),3,.7),((.5,-.5,.55),1.05,.5),((0,.15,-.4),2,.65)]:
        d=bpy.data.lights.new('09 | softbox','AREA');d.energy=power;d.shape='DISK';d.size=size
        o=bpy.data.objects.new(d.name,d);col.objects.link(o);o.location=loc;o.rotation_euler=(-o.location).to_track_quat('-Z','Y').to_euler()
    cams={'front':camera(scene,col,'09 | Front',(.12,-.42,.62),(0,-.005,0)),
          'rear':camera(scene,col,'09 | Rear',(.16,-.38,-.48),(0,-.005,-.025))}
    cams['front'].data.ortho_scale=.60;cams['rear'].data.ortho_scale=.72
    exposure={'front':-1.2,'rear':.3};scene.view_settings.exposure=exposure['front']
    scene.camera=cams['front']
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(HERE/'SH-101-power-io-assembly.blend'),compress=True,copy=True)
    if not opt.no_render:
        for view,cam in cams.items():
            scene.camera=cam;scene.view_settings.exposure=exposure[view]
            # Only layer exclusion flags of the NEW scene change, never shared objects.
            for lc in scene.view_layers[0].layer_collection.children:
                if lc.collection==col:continue
                # The studio backdrop stands behind the panels and would hide the boards from the rear.
                if view=='rear' and any(k in lc.name for k in ['Front panel','ControlBoard','Standoffs, screws, rails','1U panel (','Studio','softboxes','camera and lights']):lc.exclude=True
            for o in scene.objects:         # screws of the tile panel, which the rear view leaves out
                if view=='rear' and o.name.startswith('07 | 1U M3') and 'button head' in o.name:o.hide_render=True
            out=(work/f'preview-{view}.png') if opt.percent<100 else HERE/f'SH-101-power-io-{view}.png'
            scene.render.filepath=str(out);bpy.ops.render.render(write_still=True,scene=scene.name)
            if out.stat().st_size>=5_000_000:raise RuntimeError('PNG exceeds 5 MB')

if __name__=='__main__':main()
