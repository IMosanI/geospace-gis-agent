"""Deterministic discrete classes with explicit missing values and true legends."""
import math
import numpy as np
from .models import SCHEMES

def numeric(values, name):
    result=[]
    for value in values:
        if value is None: result.append(np.nan)
        elif isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value): raise ValueError(name+' must contain finite numeric values or null')
        else: result.append(float(value))
    return np.asarray(result,dtype='float64')

def classify(values, scheme, classes=5, breaks=None, class_min=None):
    if scheme not in SCHEMES: raise ValueError('unsupported classification scheme')
    if scheme=='categorical':
        keys=[]
        for value in values:
            if value is None:key=None
            elif isinstance(value,bool):key=('boolean',str(value).lower())
            elif isinstance(value,(int,float)) and math.isfinite(value):key=('number',value)
            elif isinstance(value,str):key=('string',value)
            else:raise ValueError('categorical fields must contain finite JSON scalar values')
            keys.append(key)
        unique=sorted(set(key for key in keys if key is not None))
        if not unique or len(unique)>32:raise ValueError('categorical maps require 1–32 non-null categories')
        indices=np.array([unique.index(key) if key is not None else -1 for key in keys])
        labels=[str(int(key[1])) if key[0]=='number' and float(key[1]).is_integer() else str(key[1]) for key in unique]
        labels=[label+' ('+key[0]+')' if labels.count(label)>1 else label for key,label in zip(unique,labels)]
        return {'indices':indices,'bins':[],'labels':labels,'counts':[int(np.sum(indices==i)) for i in range(len(unique))],'actual_classes':len(unique),'category_types':[key[0] for key in unique]}
    arr=numeric(values,'classification field');valid=np.isfinite(arr);v=arr[valid]
    if not len(v): raise ValueError('classification requires at least one finite value')
    if len(v)>2000: raise ValueError('classification supports at most 2000 features')
    if scheme=='geometric' and v.min()<=0:raise ValueError('geometric classification requires positive values')
    k=min(classes,len(np.unique(v)))
    if scheme=='manual':
        bins=np.asarray(breaks or [],dtype=float)
        lower_bound=float(v.min()) if class_min is None else float(class_min)
        if not len(bins) or not np.all(np.isfinite(bins)) or np.any(np.diff(bins)<=0) or bins[-1]<v.max() or bins[0]<lower_bound or lower_bound>v.min(): raise ValueError('manual breaks and lower bound must be increasing and cover the data minimum and maximum')
    elif k==1: bins=np.array([v.max()])
    elif scheme=='natural_breaks':
        from sklearn.cluster import KMeans
        model=KMeans(n_clusters=k,n_init=10,random_state=0).fit(v.reshape(-1,1))
        bins=np.sort([v[model.labels_==i].max() for i in range(k)])
    elif scheme in ('geometric','pretty'):
        if scheme=='geometric':
            if v.min()<=0: raise ValueError('geometric classification requires positive values')
            bins=np.geomspace(v.min(),v.max(),k+1)[1:]
        else:
            from matplotlib.ticker import MaxNLocator
            bins=MaxNLocator(nbins=k).tick_values(v.min(),v.max())
            bins=bins[(bins>v.min()) & (bins<v.max())]
            bins=np.append(bins,v.max())
    else:
        import mapclassify as mc
        classifiers={'quantile':lambda:mc.Quantiles(v,k=k),'equal':lambda:mc.EqualInterval(v,k=k),'fisher_jenks':lambda:mc.FisherJenks(v,k=k),'std_mean':lambda:mc.StdMean(v),'percentiles':lambda:mc.Percentiles(v),'headtail':lambda:mc.HeadTailBreaks(v),'boxplot':lambda:mc.BoxPlot(v)}
        bins=classifiers[scheme]().bins
    bins=np.unique(np.asarray(bins,dtype=float))
    if scheme!='manual' or class_min is None:bins=bins[bins>=v.min()]
    if len(bins)>32 or not np.all(np.isfinite(bins)): raise ValueError('classification produced invalid or too many breaks')
    indices=np.full(len(arr),-1,dtype=int);indices[valid]=np.searchsorted(bins,arr[valid],side='left')
    if np.any(indices>=len(bins)): raise ValueError('classification does not cover values')
    labels=[];lower=float(class_min) if scheme=='manual' and class_min is not None else float(v.min())
    # Precision is increased when adjacent distinct bounds would otherwise print identically.
    precision=6
    limits=np.unique(np.concatenate(([lower],bins)))
    while precision<17 and len({format(x,f'.{precision}g') for x in limits})<len(limits):precision+=1
    for i,upper in enumerate(bins):
        labels.append(('[' if i==0 else '(')+format(lower,f'.{precision}g')+', '+format(upper,f'.{precision}g')+']');lower=float(upper)
    return {'indices':indices,'bins':bins.tolist(),'labels':labels,'counts':[int(np.sum(indices==i)) for i in range(len(bins))],'actual_classes':len(bins),'minimum':float(v.min()),'maximum':float(v.max()),'class_min':float(class_min) if class_min is not None else float(v.min()),'fixed_domain':class_min is not None}
