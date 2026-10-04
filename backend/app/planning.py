"""Bounded natural-language template planning: Jev chooses, code binds typed DAGs."""
import math,re
from uuid import uuid4
from datetime import datetime,timezone
from pydantic import Field,field_validator
from .schemas import StrictModel,WorkflowRequest
from .resource_models import InsarInput
from .jev import choose_tool,JevUnavailable
from .workflows import compile_workflow
from .registry import get_registration
from .json_values import finite_web_number

class PlanRequest(StrictModel):
    goal:str=Field(min_length=3,max_length=1000)
    dataset_id:str|None=Field(default=None,min_length=1,max_length=128)
    raster_id:str|None=Field(default=None,min_length=1,max_length=128)
    threshold:float|None=None
    distance_m:float|None=None
    insar:dict|None=None
    @field_validator('threshold','distance_m',mode='before')
    @classmethod
    def numeric(cls,value):
        if value is not None and not finite_web_number(value):raise ValueError('plan parameters must be finite numeric values, not booleans')
        return value


def scalar(goal,default):
    match=re.search(r'(?:大于等于|小于等于|不低于|不高于|>=|<=|≥|≤|大于|小于|高于|低于|>|<|阈值)\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)',goal,re.I)
    value=float(match.group(1)) if match else default
    operator='gte'
    if match:
        text=match.group(0)
        if any(x in text for x in ['小于等于','不高于','<=','≤']):operator='lte'
        elif any(x in text for x in ['小于','低于','<']):operator='lt'
        elif not any(x in text for x in ['大于等于','不低于','>=','≥']) and any(x in text for x in ['大于','高于','>']):operator='gt'
    return value,operator,bool(match)


def make_plan(request,store):
    dataset=store.get_dataset(request.dataset_id)[0] if request.dataset_id and store.get_dataset(request.dataset_id) else None
    raster=store.get_raster(request.raster_id)[0] if request.raster_id and store.get_raster(request.raster_id) else None
    if request.dataset_id and dataset is None:raise ValueError('selected vector dataset does not exist')
    if request.raster_id and raster is None:raise ValueError('selected raster does not exist')
    if request.insar is not None and set(request.insar)-{'band','quantity','unit','positive_direction','reference'}:raise ValueError('unknown InSAR planning parameter')
    insar=request.insar or (raster.provenance.get('insar') if raster else None)
    candidates=[]
    if raster and raster.count>=2:
        candidates.append({'id':'workflow.vegetation','description':'Calculate NDVI with selected explicit red/NIR bands, apply a numeric NDVI threshold, compute selected area, and export selected pixel-center map. No SAR/InSAR processing.'})
    if raster and insar and dataset:
        candidates.append({'id':'workflow.insar_facilities','description':'Use an existing LOS displacement/velocity raster with declared units/sign/reference, extract magnitude anomalies, buffer them, intersect selected facilities and export a thematic map. Does not interpret LOS as vertical subsidence.'})
    if dataset and any(field.name=='category' for field in dataset.fields):
        candidates.append({'id':'workflow.facility_coverage','description':'Fixed facility example: select category=school, buffer schools, select category=hospital, intersect nearby hospitals and export map. Other category values require manual tools.'})
    required={'workflow.vegetation':['raster.ndvi','raster.threshold','raster.stats','raster.points','map.compose'],
              'workflow.insar_facilities':['insar.normalize','insar.anomaly','vector.buffer','vector.intersection','map.compose'],
              'workflow.facility_coverage':['vector.query','vector.buffer','vector.intersection','map.compose']}
    candidates=[candidate for candidate in candidates if all(get_registration(id) is not None for id in required[candidate['id']])]
    if not candidates:raise ValueError('no supported template has the required selected resources')
    # Only derived identities/band metadata; never pixels, features, references or asset URLs.
    metadata={'selected_vector':None if dataset is None else {'id':dataset.id,'name':dataset.name[:120],'fields':[field.name[:120] for field in dataset.fields[:30]]},
              'selected_raster':None if raster is None else {'id':raster.id,'name':raster.name[:120],'role':raster.role,'count':raster.count}}
    decision=choose_tool(request.goal,candidates,dataset=metadata)
    decision={**decision,'decision_scope':'workflow_template_selection'}
    selected=decision['choice']
    if selected not in {item['id'] for item in candidates}|{'unsupported'}:raise JevUnavailable('planner selected an unavailable template')
    if selected=='unsupported':return {'id':str(uuid4()),'goal':request.goal,'created_at':datetime.now(timezone.utc).isoformat(),'decision':decision,'graph':None,'notes':['当前有界模板不支持该描述；可使用独立工具。'],'parameters':{}}
    distance=request.distance_m
    distance_match=re.search(r'([0-9]+(?:[.][0-9]+)?)[ ]*(km|千米|公里|米|m)(?![a-zA-Z/])',request.goal,re.I)
    if distance is None:distance=float(distance_match.group(1))*(1000 if distance_match.group(2).lower() in ('km','千米','公里') else 1) if distance_match else (3000 if selected=='workflow.facility_coverage' else 300)
    if not finite_web_number(distance) or not 0<distance<=100000:raise ValueError('buffer distance must be finite and within 100km')
    threshold,operator,parsed=scalar(request.goal,.4 if selected=='workflow.vegetation' else 15)
    if request.threshold is not None:threshold=request.threshold
    if not finite_web_number(threshold):raise ValueError('threshold must be finite numeric')
    notes=['这是有界模板草稿；核对波段、比较边界、单位、参考信息和来源后再执行。']
    if not parsed and request.threshold is None:notes.append('未找到明确阈值，使用可编辑默认值。')
    vector={'kind':'dataset','id':dataset.id} if dataset else None
    source={'kind':'raster','id':raster.id} if raster else None
    nodes=[]
    def node(id,tool,input):nodes.append({'id':id,'tool_id':tool,'input':input})
    def ref(id):return {'node_id':id}
    if selected=='workflow.vegetation':
        if not -1<=threshold<=1:raise ValueError('NDVI threshold must lie in [-1,1]')
        quality=next((band.index for band in raster.bands if 'quality' in band.name.lower() or 'scl' in band.name.lower()),None)
        node('ndvi','raster.ndvi',{'source':source,'red_band':1,'nir_band':2,'quality_band':quality,'quality_values':[4,5,6]})
        minimum,maximum=-1.,1.
        if operator in ('gte','gt'):minimum=math.nextafter(threshold,math.inf) if operator=='gt' else threshold
        else:maximum=math.nextafter(threshold,-math.inf) if operator=='lt' else threshold
        node('threshold','raster.threshold',{'source':ref('ndvi'),'band':1,'minimum':minimum,'maximum':maximum})
        node('statistics','raster.stats',{'source':ref('threshold'),'band':1})
        node('pixels','raster.points',{'source':ref('threshold'),'band':1,'minimum':1,'maximum':1,'max_features':2000})
        node('map','map.compose',{'source':ref('pixels'),'title':'NDVI阈值像元专题图','legend':'按已确认NDVI阈值筛选'})
        notes.append('默认red=1、NIR=2；必须核对真实波段含义。质量类别4/5/6仅用于对应分类源。超过2000点时须先裁剪，系统不截断。')
    elif selected=='workflow.insar_facilities':
        if threshold<=0:raise ValueError('InSAR magnitude threshold must be positive')
        parameters=InsarInput.model_validate({'source':source,'band':1,**insar}).model_dump(mode='json')
        node('normalize','insar.normalize',parameters)
        canonical={**parameters,'source':ref('normalize'),'unit':'mm/year' if parameters['quantity']=='velocity' else 'mm','positive_direction':'toward'}
        node('anomaly','insar.anomaly',{**canonical,'absolute_threshold_mm':threshold})
        node('buffer','vector.buffer',{'source':ref('anomaly'),'distance':distance,'unit':'m','dissolve':True})
        node('facilities','vector.intersection',{'left':vector,'right':ref('buffer')})
        node('map','map.compose',{'source':ref('facilities'),'title':'LOS异常区邻近设施专题图','legend':'邻近设施（非风险等级）','extent':list(raster.bounds)})
    else:
        node('schools','vector.query',{'source':vector,'field':'category','operator':'eq','value':'school'})
        node('hospitals','vector.query',{'source':vector,'field':'category','operator':'eq','value':'hospital'})
        node('buffer','vector.buffer',{'source':ref('schools'),'distance':distance,'unit':'m','dissolve':True})
        node('nearby','vector.intersection',{'left':ref('hospitals'),'right':ref('buffer')})
        node('map','map.compose',{'source':ref('nearby'),'title':'学校缓冲区医院筛选图','legend':'匹配医院'})
        notes.append('固定category=school/hospital条件；必须核对所选数据的分类编码。')
    graph=WorkflowRequest.model_validate({'schema_version':'1.0.0','name':request.goal[:200],'nodes':nodes,'output_node_id':'map','context':{'client':'web','crs':'EPSG:4326'}})
    compile_workflow(graph,store)
    return {'id':str(uuid4()),'goal':request.goal,'created_at':datetime.now(timezone.utc).isoformat(),'decision':decision,'graph':graph.model_dump(mode='json'),'notes':notes,'parameters':{'threshold':threshold,'comparison':operator,'distance_m':distance}}
