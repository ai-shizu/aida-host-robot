# usage: mk3mf.py name out.3mf blockers.json
# blockers.json: list of dicts {type:'box'|'cyl_z'|'cyl_x'|'ring_z', ...} in ORIENTED part coordinates
import sys, json, zipfile, numpy as np, trimesh, uuid, shutil, os
name, out = sys.argv[1], sys.argv[2]
bl = json.load(open(sys.argv[3])) if len(sys.argv)>3 else []
m = trimesh.load(f'/workspace/aida-slicer-verify/oriented/{name}.stl')
b = m.bounds; c = (b[0]+b[1])/2
def mesh_xml(mesh):
    v=''.join(f'<vertex x="{x-c[0]:.6f}" y="{y-c[1]:.6f}" z="{z-c[2]:.6f}"/>' for x,y,z in mesh.vertices)
    t=''.join(f'<triangle v1="{a}" v2="{b_}" v3="{c_}"/>' for a,b_,c_ in mesh.faces)
    return v,t
def mk(d):
    t=d['type']
    if t=='box':
        lo=np.array(d['lo']); hi=np.array(d['hi'])
        g=trimesh.creation.box(extents=hi-lo); g.apply_translation((lo+hi)/2)
    elif t=='cyl_z':
        g=trimesh.creation.cylinder(radius=d['r'], height=d['z1']-d['z0'], sections=d.get('sec',64))
        g.apply_translation([d['cx'],d['cy'],(d['z0']+d['z1'])/2])
    elif t=='cyl_x':
        g=trimesh.creation.cylinder(radius=d['r'], height=d['x1']-d['x0'], sections=d.get('sec',64))
        g.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2,[0,1,0]))
        g.apply_translation([(d['x0']+d['x1'])/2,d['cy'],d['cz']])
    elif t=='cyl_y':
        g=trimesh.creation.cylinder(radius=d['r'], height=d['y1']-d['y0'], sections=d.get('sec',64))
        g.apply_transform(trimesh.transformations.rotation_matrix(np.pi/2,[1,0,0]))
        g.apply_translation([d['cx'],(d['y0']+d['y1'])/2,d['cz']])
    elif t=='ring_z':
        g=trimesh.creation.annulus(r_min=d['r0'], r_max=d['r1'], height=d['z1']-d['z0'], sections=d.get('sec',96))
        g.apply_translation([d['cx'],d['cy'],(d['z0']+d['z1'])/2])
    else: raise ValueError(t)
    assert g.is_watertight, d
    return g
objs=[]; parts=[]
allm=[('normal_part', name+'.stl', m)] + [(d.get('subtype','support_blocker'), d.get('label','blocker'), mk(d)) for d in bl]
for i,(sub,lab,mesh) in enumerate(allm):
    oid=i+1
    v,t=mesh_xml(mesh)
    objs.append(f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{oid}" p:UUID="00010000-81cb-4c03-9d28-{oid:012d}" type="model">
   <mesh>
    <vertices>{v}</vertices>
    <triangles>{t}</triangles>
   </mesh>
  </object>
 </resources>
 <build/>
</model>''')
    parts.append((oid,sub,lab,len(mesh.faces)))
root_id=len(allm)+1
comps=''.join(f'    <component p:path="/3D/Objects/object_{oid}.model" objectid="{oid}" p:UUID="00010000-b206-40ff-9872-{oid:012d}" transform="1 0 0 0 1 0 0 0 1 {c[0]:.6f} {c[1]:.6f} {c[2]:.6f}"/>\n' for oid,_,_,_ in parts)
model=f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="Application">BambuStudio-02.09.02.65</metadata>
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{root_id}" p:UUID="00000001-61cb-4c03-9d28-80fed5dfa1dc" type="model">
   <components>
{comps}   </components>
  </object>
 </resources>
 <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">
  <item objectid="{root_id}" p:UUID="00000002-b1ec-4553-aec9-835e5b724bb4" transform="1 0 0 0 1 0 0 0 1 128 128 0" printable="1"/>
 </build>
</model>'''
ps=''.join(f'''    <part id="{oid}" subtype="{sub}" uuid="{uuid.uuid4()}">
      <metadata key="name" value="{lab}"/>
      <metadata key="matrix" value="1 0 0 {c[0]:.6f} 0 1 0 {c[1]:.6f} 0 0 1 {c[2]:.6f} 0 0 0 1"/>
      <mesh_stat face_count="{nf}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
''' for oid,sub,lab,nf in parts)
ms=f'''<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="{root_id}">
    <metadata key="name" value="{name}.stl"/>
    <metadata key="extruder" value="1"/>
    <metadata face_count="{len(m.faces)}"/>
{ps}  </object>
  <plate>
    <metadata key="plater_id" value="1"/>
    <metadata key="plater_name" value=""/>
    <metadata key="locked" value="false"/>
    <model_instance>
      <metadata key="object_id" value="{root_id}"/>
      <metadata key="instance_id" value="0"/>
      <metadata key="identify_id" value="15"/>
    </model_instance>
  </plate>
  <assemble>
  </assemble>
</config>'''
ct='''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="png" ContentType="image/png"/>
 <Default Extension="gcode" ContentType="text/x.gcode"/>
</Types>'''
rels='''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>'''
mrels='''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
'''+''.join(f' <Relationship Target="/3D/Objects/object_{oid}.model" Id="rel-{oid}" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n' for oid,_,_,_ in parts)+'</Relationships>'
with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
    z.writestr('[Content_Types].xml',ct); z.writestr('_rels/.rels',rels)
    z.writestr('3D/3dmodel.model',model); z.writestr('3D/_rels/3dmodel.model.rels',mrels)
    for (oid,_,_,_),x in zip(parts,objs): z.writestr(f'3D/Objects/object_{oid}.model',x)
    z.writestr('Metadata/model_settings.config',ms)
    if len(sys.argv)>4:
        z.writestr('Metadata/project_settings.config', open(sys.argv[4],'rb').read())
print(out, 'parts', [(p[1],p[2]) for p in parts])
