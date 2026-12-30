"""Deterministic golden data from real source TIFFs and production Python handlers."""
import base64
import json
import tempfile
from pathlib import Path
import numpy as np
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin
from app.browser_rasters import RasterPreparation, prepare
from app.raster_core import describe, opened, band_values
from app.registry import get_registration
from app.store import Store
from app.workspace_store import WorkspaceStore
from app.workspace_models import ProjectCreate, LayerCreate, ResourceRef

def source_blob(values, *, crs="EPSG:4326", transform=None, scales=None, offsets=None, mask=None):
    values=np.asarray(values,dtype="float64")
    if values.ndim == 2: values=values[None]
    transform=transform or (from_origin(113,24,.01,.01) if crs == "EPSG:4326" else from_origin(420000,2600000,30,30))
    with rasterio.Env(GDAL_TIFF_INTERNAL_MASK=True):
        with MemoryFile() as mem:
            with mem.open(driver="GTiff",width=values.shape[2],height=values.shape[1],count=values.shape[0],
                          dtype="float64",crs=crs,transform=transform,nodata=-9999) as ds:
                ds.write(values)
                if scales is not None: ds.scales=scales
                if offsets is not None: ds.offsets=offsets
                if mask is not None: ds.write_mask(np.asarray(mask,dtype="uint8")*255)
            return mem.read()

def attach(repo,project_id,blob):
    descriptor=describe(blob,"Synthetic browser raster")
    repo.store.save_raster(descriptor,blob)
    project=repo.add_layer(project_id,LayerCreate(name=descriptor.name,resource=ResourceRef(kind="raster",id=descriptor.id,version=descriptor.version)))
    layer=project.layers[-1]
    return {"kind":"raster","id":descriptor.id},{"layer_id":layer.id,"resource":layer.resource.model_dump(mode="json")}

def request_for(reference,binding,tool="raster.index",**params):
    defaults={"index":"NDVI","band_a":1,"band_b":2} if tool=="raster.index" else {
        "band":1,"quantity":"velocity","unit":"mm/year","positive_direction":"toward","reference":"synthetic stable reference"}
    return {"request":{"request_key":"synthetic-browser-key","tool_id":tool,"implementation_id":"browser-raster",
                       "input":{"source":reference,**defaults,**params},"output_name":"Synthetic browser result"},
            "tool_version":"1.0.0","engine_version":"1.0.0","sources":{"source":binding}}

def truth(store,payload):
    registration=get_registration(payload["request"]["tool_id"])
    data=registration.model.model_validate(payload["request"]["input"])
    staged=registration.handler(data,store)
    with opened(staged.raster[1]) as ds:
        pixels=ds.read(1); valid=ds.read_masks(1)>0
    return staged, [float(v) if ok else None for v,ok in zip(pixels.flat,valid.flat)]

def generate(fixtures=None):
    specs=[]
    basic=[[[8,2,0],[3,-9999,4]],[[2,8,0],[3,1,2]]]
    for index in ("NDVI","NDWI","MNDWI","NDBI"): specs.append((index.lower(),source_blob(basic), "raster.index",{"index":index}))
    negatives=[[[2,-2,-2],[1,0,5]],[[-1,1,-1],[-1,0,1]]]
    for policy in ("mask","allow_clipped"): specs.append(("negative_"+policy,source_blob(negatives),"raster.index",{"negative_reflectance":policy}))
    specs.append(("calibrated_once",source_blob([[[20,0,-9999],[1,2,3]],[[5,1,2],[3,4,5]]],scales=(.1,.2),offsets=(-.1,.3)),"raster.index",{}))
    specs.append(("internal_mask",source_blob(basic,mask=[[1,0,1],[1,1,0]]),"raster.index",{}))
    specs.append(("all_nodata",source_blob(np.full((2,2,3),-9999.)),"raster.index",{}))
    specs.append(("projected_3857",source_blob(basic,crs="EPSG:3857"),"raster.index",{"index":"NDBI"}))
    for name,quantity,unit,direction in (("velocity_m_away","velocity","m/year","away"),
         ("displacement_mm_toward","displacement","mm","toward"),("displacement_m_away","displacement","m","away")):
        specs.append((name,source_blob([[.001,-.002,-9999],[0,.02,-.03]],scales=(2,),offsets=(.001,)),"insar.normalize",
                      {"quantity":quantity,"unit":unit,"positive_direction":direction}))
    cases=[]
    with tempfile.TemporaryDirectory() as tmp:
        store=Store(Path(tmp)/"golden.sqlite3"); repo=WorkspaceStore(store)
        project=repo.create_project(ProjectCreate(name="Synthetic golden project"))
        for number,(name,blob,tool,params) in enumerate(specs,1):
            if fixtures is None:
                # GDAL builds can compress identical internal masks differently.
                # Check the generated input, then hash the exact bytes used by the browser.
                sources=Path(__file__).resolve().parents[2]/'packages/gis-core/tests/fixtures/browser-raster-sources'
                saved=(sources/(name+'.tif')).read_bytes()
                if saved != blob:
                    with opened(saved) as original, opened(blob) as generated:
                        assert original.profile == generated.profile, name
                        assert original.scales == generated.scales and original.offsets == generated.offsets, name
                        np.testing.assert_array_equal(original.read(), generated.read(), err_msg=name)
                        np.testing.assert_array_equal(original.read_masks(), generated.read_masks(), err_msg=name)
                blob=saved
            reference,binding=attach(repo,project.id,blob); payload=request_for(reference,binding,tool,**params)
            snapshot=prepare(repo,project.id,RasterPreparation.model_validate(payload))
            staged,values=truth(store,payload)
            stable_id="00000000-0000-4000-8000-"+str(number).zfill(12)
            snapshot["input"]["source"]["id"]=stable_id
            snapshot["source"]["resource"]["id"]=stable_id
            snapshot["source"]["layer_id"]="10000000-0000-4000-8000-"+str(number).zfill(12)
            cases.append({"name":name,"snapshot":snapshot,"expected":{"values":values,"metadata":staged.artifact["metadata"],"grid":snapshot["grid"]}})
            if fixtures: (fixtures/(name+".tif")).write_bytes(blob)
    return {"schema_version":"1.0.0","cases":cases}

if __name__=="__main__":
    target=Path(__file__).resolve().parents[2]/"packages/gis-core/tests/fixtures/browser-raster-golden.json"
    fixtures=target.parent/"browser-raster-sources"; fixtures.mkdir(parents=True,exist_ok=True)
    data=generate(fixtures); target.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2)+"\n",encoding="utf-8")
    print("Generated",len(data["cases"]),"cases:",target)
