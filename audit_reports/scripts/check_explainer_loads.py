import sys
import os
sys.path.insert(0, os.path.abspath('backend'))
from app.core.database import SessionLocal
from app.solver.infeasibility_explainer import InfeasibilityExplainer
from app.models import SchedulingRequirement, Room, CentralSlot, ComponentType

db = SessionLocal()
reqs = db.query(SchedulingRequirement).all()
fac_loads = {}
for req in reqs:
    comp = req.course_component
    dur = 2 if comp.component_type == ComponentType.PRACTICAL else 1
    for alloc in comp.allocations:
        fid = alloc.faculty_id
        f = alloc.faculty
        if fid not in fac_loads:
            fac_loads[fid] = {'code': f.primary_code, 'name': f.full_name, 'hours': 0, 'courses': set(), 'req_count': 0}
        fac_loads[fid]['hours'] += dur
        fac_loads[fid]['req_count'] += 1
        c_code = comp.course_offering.course.course_code if (comp.course_offering and comp.course_offering.course) else 'Course'
        fac_loads[fid]['courses'].add(c_code)

sorted_loads = sorted(fac_loads.values(), key=lambda x: x['hours'], reverse=True)
print('=== FACULTY LOADS COMPUTED BY INFEASIBILITY EXPLAINER ===')
for d in sorted_loads:
    print(f"{d['code']:5s} ({d['name'][:30]:30s}): {d['hours']:2d} hrs ({d['req_count']} hits) across courses: {list(d['courses'])}")
