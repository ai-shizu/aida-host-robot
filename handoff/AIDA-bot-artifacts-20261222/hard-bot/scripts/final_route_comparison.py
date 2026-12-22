# Final fixed-assumption route comparison evidence. Coordinates are sphere-centred mm.
# Set AIDA_SERVO_VERIFY to the aida-servo-verify checkout before running.
import os
SERVO_VERIFY = os.environ.get("AIDA_SERVO_VERIFY", "aida-servo-verify")
exec(open(os.path.join(SERVO_VERIFY, 'evaluate_custom_routes.py')).read().split("if __name__")[0])
import numpy as np,json,math

servo_exit=(6.1,0,-12.2)
signal_wire=[
 (6.1,0,-12.2),(12,0,-11),(16,0,-13),(16,16,-13),(16,18,-15),(16,28,-16),
 (18,28,-18),(20,28,-23),(20,28,-30),(-6,28,-30),(-3.5,27.8,-27.5)
]
resistor={
 'axis_start':(16.5,27.8,-27.5),'axis_end':(-3.5,27.8,-27.5),'envelope_diameter_mm':3.0,'envelope_length_mm':20.0,
 'gpio12_pin_tail':(16.51,28.8,-25.07),
}
p68_power=[
 (6.1,0,-12.2),(9,0,-13),(13,-8,-13),(15,-12,-11),(15,-16,-11),(16,-17,-11),(17,-18,-11),
 (20,-19,-12),(28,-20,-14),(33,-22,-17),(33,-24,-22),(33,-32,-23.5),(20,-32,-24.5),
 (17,-34,-25.5),(17,-34,-46),(17.78,-36.7,-49)
]
# point-to-resistor-axis distance, ignoring final intentional 3 mm of wire at the joint
def point_seg_dist(p,a,b):
 p=np.array(p);a=np.array(a);b=np.array(b);ab=b-a;t=np.dot(p-a,ab)/np.dot(ab,ab);t=np.clip(t,0,1);return float(np.linalg.norm(p-(a+t*ab)))
sw=sample(signal_wire,.1)
seg=np.linalg.norm(np.diff(sw,axis=0),axis=1)
remaining=np.r_[np.cumsum(seg[::-1])[::-1],0]
resd=[point_seg_dist(p,resistor['axis_start'],resistor['axis_end']) for p,rem in zip(sw,remaining) if rem>3.0]
res_wire_center_gap=min(resd)

MS68=meshes('production_d24v22f6',pr58_esp32=True)
MS73=meshes('dual_d30_rotated_validation',pr58_esp32=True)
rows={}
for layout,ms in [('production_layout',MS68),('dual_d30_layout',MS73)]:
 rows['signal_wire_'+layout]=evalroute('signal_wire_to_220r_far_end',signal_wire,.6,ms)
 rows['resistor_envelope_'+layout]=evalroute('carrier_backside_220r_envelope',[resistor['axis_start'],resistor['axis_end']],1.5,ms)
rows['signal_to_resistor_axis']={'minimum_centerline_distance_excluding_final_3mm_joint_mm':round(res_wire_center_gap,3),'surface_gap_between_od1p2_wire_and_od3p0_resistor_mm':round(res_wire_center_gap-0.6-1.5,3)}
rows['pr68_single_power_wire_radius0p6']=evalroute('pr68_direct_power_single_wire',p68_power,.6,MS68)
rows['pr68_power_pair_envelope_radius1p2']=evalroute('pr68_direct_power_pair_envelope',p68_power,1.2,MS68)
# PR73 single and paired envelope using existing high-z probe polylines.
for key,file in [('gnd','wide_path_gnd.npy'),('out','wide_path_out.npy')]:
 pts=np.load(os.path.join(SERVO_VERIFY, file))
 rows['pr73_power_'+key+'_single_radius0p6']=evalroute('pr73_power_'+key+'_single',pts,.6,MS73)
 rows['pr73_power_'+key+'_pair_envelope_radius1p2']=evalroute('pr73_power_'+key+'_pair_envelope',pts,1.2,MS73)
meta={
 'fixed_assumptions':{
  'servo_exit':servo_exit,'wire_outer_diameter_mm':1.2,'gpio12_x_mm':16.51,
  'esp32_orientation':'USB end toward +x and J1/GPIO12 on the upper header row, making GPIO12 x positive',
  'esp32_envelope':'PR58 direct-solder envelope 63.4x8x25.4 centered y=37.64, replacing the older y=35.1 CAD envelope',
  'resistor_position':'behind the ESP32 carrier, horizontally toward -x below the upper pin row',
 },
 'results':rows,
}
json.dump(meta,open(os.path.join(SERVO_VERIFY, 'final_route_comparison.json'),'w'),indent=2)
for k,v in rows.items():
 if isinstance(v,dict) and 'worst' in v:print(k,'len',v['length_mm'],'worst',v['worst'][:4])
 else:print(k,v)
