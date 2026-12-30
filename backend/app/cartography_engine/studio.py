"""On-demand print sheets. Only numeric series and stored map assets are accepted."""
import io
import math
from typing import Annotated, Literal

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image
from pydantic import Field, model_validator

from ..schemas import StrictModel
from ..store import Store, get_store

router = APIRouter()
PALETTES = {
    'ocean': ['#205988', '#cc6435', '#168173', '#825b9d', '#b49630', '#526476'],
    'accessible': ['#0072B2', '#D55E00', '#009E73', '#CC79A7', '#E69F00', '#56B4E9'],
    'ink': ['#222222', '#888888', '#555555', '#aaaaaa', '#444444', '#cccccc'],
    'earth': ['#216759', '#b05b32', '#8b923d', '#465f84', '#983a63', '#9e7438'],
}
MEDIA = {'png': 'image/png', 'pdf': 'application/pdf', 'svg': 'image/svg+xml', 'tiff': 'image/tiff'}
Label = Annotated[str, Field(max_length=100, pattern=r'^[^\x00-\x1f]*$')]
Number = Annotated[float, Field(strict=True, ge=-1e100, le=1e100)]
Column = Annotated[list[Number | None], Field(max_length=10000)]


class Panel(StrictModel):
    kind: Literal['map','bars','histogram','line','scatter','box','violin','grouped','stacked','correlation','matrix','shap','detector','seasonal']
    title: Label = ''
    xlabel: Label = ''
    ylabel: Label = ''
    asset: str | None = Field(default=None, pattern=r'^[a-zA-Z0-9-]{1,128}$')
    names: list[Label] = Field(default_factory=list, max_length=10)
    series: list[Column] = Field(default_factory=list, max_length=10)
    labels: list[Label] = Field(default_factory=list, max_length=10000)
    x: Column = []
    error: Column = []
    bins: int = Field(0, ge=0, le=50)
    decimals: int = Field(2, ge=0, le=6)
    period: int = Field(12,ge=2,le=365)
    regression: bool = True
    show_values: bool = True
    order: Literal['desc','asc','report'] = 'report'
    limit: int = Field(12, ge=1, le=50)
    lower: Number | None = None
    upper: Number | None = None

    @model_validator(mode='after')
    def consistent(self):
        if self.kind == 'map':
            if not self.asset:
                raise ValueError('请选择已生成的地图')
            return self
        if not self.series or len(self.names) != len(self.series) or not self.series[0]:
            raise ValueError('请选择数值列')
        n = len(self.series[0])
        if any(len(col) != n for col in self.series + [self.labels, self.x, self.error] if col) or any(not col for col in self.series):
            raise ValueError('各列长度必须一致')
        if self.kind == 'scatter' and not self.x:
            raise ValueError('散点图需要横轴数值列')
        if self.kind == 'matrix' and n > 20:
            raise ValueError('矩阵最多显示 20 行')
        if self.kind in ('line','grouped','stacked') and len(self.series)>6:
            raise ValueError('最多同时比较 6 条序列')
        if self.error and any(e is not None and e<0 for e in self.error):
            raise ValueError('误差幅度须为非负值')
        if self.lower is not None and self.upper is not None and self.lower>=self.upper:
            raise ValueError('坐标轴上限须大于下限')
        return self


class Sheet(StrictModel):
    width: float = Field(180, ge=60, le=320)
    height: float = Field(110, ge=45, le=420)
    dpi: Literal[120,300,600] = 300
    fmt: Literal['png','pdf','svg','tiff'] = 'png'
    shared: bool = False
    signed: bool = False
    family: Literal['sans','serif'] = 'sans'
    palette: Literal['ocean','accessible','ink','earth'] = 'ocean'
    font: float = Field(8, ge=6, le=14)
    stroke: float = Field(1.2, ge=.4, le=3)
    columns: int = Field(2, ge=1, le=3)
    panels: list[Panel] = Field(min_length=1, max_length=6)

    @model_validator(mode='after')
    def budget(self):
        if self.width*self.height*(self.dpi/25.4)**2>20_000_000:
            raise ValueError('画布超过 2000 万像素，请降低分辨率或缩小图幅')
        if sum(len(c) for p in self.panels for c in p.series)>120000:
            raise ValueError('图表数值总数超过 12 万')
        return self


def histogram_edges(y, bins):
    from matplotlib.ticker import MaxNLocator

    low, high = float(y.min()), float(y.max())
    if low == high:
        pad=max(.5,abs(low)*.05)
        return np.array([low-pad, high+pad])
    if bins:
        return np.linspace(low,high,bins+1)
    return MaxNLocator(nbins=min(16,math.ceil(math.sqrt(len(y)))),steps=[1,2,2.5,5,10]).tick_values(low,high)


def detector(data):
    # Population variance ratio on exactly the same complete observations.
    complete=data[:,np.isfinite(data).all(axis=0)]
    if len(data)<2 or complete.shape[1]<3:
        raise ValueError('第一列为响应，后续为离散因子，至少三条完整观测')
    y=complete[0]
    if np.ptp(y)==0:
        raise ValueError('响应列不能为常数')
    x=complete[1:]
    if any(len(np.unique(v))<2 or len(np.unique(v))>=len(y) for v in x):
        raise ValueError('请先对每个因子分层，避免常数或每条观测各占一层')
    out=np.empty((len(x),len(x)))
    for i,j in np.ndindex(out.shape):
        _,idx=np.unique(x[[i,j]].T,axis=0,return_inverse=True)
        idx=idx.ravel()
        if len(np.unique(idx))==len(y):
            raise ValueError('交互后每层仅一个观测，请减少层数')
        means=np.bincount(idx,y)/np.bincount(idx)
        out[i,j]=np.clip(1-np.mean((y-means[idx])**2)/np.var(y),0,1)
    return out,len(y)


def decomposition(y,period):
    if not np.isfinite(y).all() or len(y)<period*2:
        raise ValueError('经典加法分解需要连续完整的等间隔数据，至少两个周期')
    weights=np.ones(period)/period
    if not period%2:
        weights=np.convolve(weights,[.5,.5])
    trend=np.full_like(y,np.nan,dtype=float)
    half=len(weights)//2
    trend[half:-half]=np.convolve(y,weights,'valid')
    levels=np.array([np.nanmean((y-trend)[i::period]) for i in range(period)])
    seasonal=(levels-levels.mean())[np.arange(len(y))%period]
    return trend,seasonal,y-trend-seasonal


def plot(ax, p, sheet):
    from matplotlib.ticker import MaxNLocator

    colors=PALETTES[sheet.palette]
    c=colors[0]
    size=sheet.font
    data=np.array(p.series,dtype=float)
    y=data[0]
    valid=np.isfinite(y)
    labels=np.array(p.labels or [str(i+1) for i in range(len(y))])
    if not valid.any():raise ValueError('所选列没有有效数值')
    ax.spines[['top','right']].set_visible(False)
    ax.spines[['bottom','left']].set_linewidth(.65)
    ax.tick_params(length=2.5,width=.6,pad=3)
    ax.set_axisbelow(True)
    ax.grid(axis='x' if p.kind=='bars' else 'y',color='#dde3e6',linewidth=.45)
    ax.set_xlabel(p.xlabel)
    ax.set_ylabel(p.ylabel)
    if p.kind=='shap':
        complete=data[:,np.isfinite(data).all(axis=0)]
        if not complete.shape[1]:raise ValueError('SHAP 列需要完整行')
        means=np.mean(abs(complete),axis=1)
        order=np.argsort(-means)
        ax.grid(False);ax.grid(axis='x',color='#dce3e8',lw=.5)
        ax.barh(range(len(order)),means[order],color=c,height=.65)
        ax.set_yticks(range(len(order)),labels=np.array(p.names)[order])
        ax.invert_yaxis();ax.set_ylabel('');ax.set_xlabel('Mean |SHAP|')
        return
    if p.kind=='seasonal':
        if len(data)!=1:raise ValueError('分解仅可使用一个序列')
        trend,season,resid=decomposition(y,p.period)
        for i,(part,name) in enumerate(zip((y,trend,season,resid),('Observed','Trend','Seasonal','Residual'))):
            offset=3-i
            span=np.nanmax(part)-np.nanmin(part)
            scaled=(part-np.nanmin(part))/span if span>1e-12 else np.full_like(part,.5)
            ax.plot(np.where(np.isfinite(part),offset+.78*scaled,np.nan),color=colors[i],lw=.95)
        ax.set_yticks(np.arange(4)+.39,labels=['Residual','Seasonal','Trend','Observed'])
        ax.set_xlabel(f'Observation (period = {p.period})   /   rows scaled independently')
        ax.set_ylabel('')
        return
    if p.kind=='detector':
        mat,count=detector(data)
        ax.grid(False);ax.imshow(mat,cmap='YlGnBu',vmin=0,vmax=1,aspect='auto')
        ax.set_xticks(range(len(mat)),labels=p.names[1:])
        ax.set_yticks(range(len(mat)),labels=p.names[1:])
        ax.set_xlabel(f'q   /   {p.names[0]}   /   n = {count}');ax.set_ylabel('')
        for (i,j),value in np.ndenumerate(mat):
            ax.text(j,i,f'{value:.{p.decimals}f}',ha='center',va='center',color='white' if value>.55 else '#112533')
        return
    if p.kind=='bars':
        indices=np.flatnonzero(valid)
        if p.order!='report':
            indices=indices[np.argsort(y[indices]*(1 if p.order=='asc' else -1),kind='stable')]
        idx=indices[:p.limit]
        values=y[idx]
        err=None
        if p.error:
            err=np.array(p.error,dtype=float)[idx]
            if not np.isfinite(err).all():raise ValueError('缺少误差值，请补齐或取消误差线')
        bars=ax.barh(np.arange(len(idx)),values,height=.62,color=[colors[1] if v<0 else c for v in values] if sheet.signed else c,xerr=err,capsize=2,error_kw={'elinewidth':.8})
        ax.set_yticks(np.arange(len(idx)),labels=labels[idx])
        ax.invert_yaxis()
        ax.axvline(0,color='#323b44',linewidth=.65)
        ax.spines['left'].set_visible(False)
        ax.tick_params(axis='y',length=0)
        if p.show_values:
            ax.bar_label(bars,labels=[f'{v:.{p.decimals}f}' for v in values],padding=3,fontsize=size*.92)
            ax.margins(x=.21)
    elif p.kind=='histogram':
        ax.hist(y[valid],bins=histogram_edges(y[valid],p.bins),color=c,edgecolor='white',linewidth=.65)
        ax.yaxis.set_major_locator(MaxNLocator(integer=True,nbins=5))
        ax.margins(x=.015)
    elif p.kind=='scatter':
        x=np.array(p.x,dtype=float)
        keep=valid & np.isfinite(x)
        x,y=x[keep],y[keep]
        if not len(x):raise ValueError('没有成对有效数值')
        ax.scatter(x,y,s=15,color=c,alpha=.72,linewidth=.25,edgecolor='white',rasterized=len(x)>2000)
        if p.regression:
            if len(x)<3 or np.ptp(x)==0 or np.ptp(y)==0:
                raise ValueError('回归至少需要三组成对数值，且两列均须有变化')
            from scipy.stats import linregress,t
            fit=linregress(x,y)
            grid=np.linspace(x.min(),x.max(),100)
            line=fit.intercept+fit.slope*grid
            # Pointwise confidence interval for the fitted mean, not prediction.
            radius=t.ppf(.975,len(x)-2)*fit.stderr*np.sqrt(np.var(x)+(grid-x.mean())**2)
            ax.fill_between(grid,line-radius,line+radius,color=c,alpha=.13)
            ax.plot(grid,line,color=colors[1],lw=sheet.stroke)
            note=f'y = {fit.slope:.3g}x {fit.intercept:+.3g}    R² = {fit.rvalue**2:.3f}    n = {len(x)}'
            ax.set_xlabel((p.xlabel+'\n' if p.xlabel else '')+note,fontsize=size*.92)
    elif p.kind in ('box','violin'):
        groups=[v[np.isfinite(v)] for v in data]
        if any(not len(v) for v in groups):raise ValueError('存在全空列')
        if p.kind=='violin':
            if any(np.ptp(v)==0 for v in groups):raise ValueError('小提琴图每列需要至少两个不同的值')
            for body in ax.violinplot(groups,showmedians=True)['bodies']:
                body.set_facecolor(c)
        else:
            ax.boxplot(groups,patch_artist=True,boxprops=dict(facecolor=c,alpha=.8),medianprops=dict(color='#111',lw=1.2))
        ax.set_xticks(range(1,len(groups)+1),labels=p.names)
    elif p.kind in ('matrix','correlation'):
        corr=p.kind=='correlation'
        if corr:
            complete=data[:,np.isfinite(data).all(axis=0)]
            if len(data)<2 or complete.shape[1]<2 or np.any(np.ptp(complete,axis=1)==0):
                raise ValueError('相关矩阵至少需要两列有变化的完整成对数据')
            mat=np.corrcoef(complete)
            ax.set_xlabel(f'Pearson r   ·   n = {complete.shape[1]}')
        else:
            mat=data.T
        ax.grid(False)
        cmap='Greys' if sheet.palette=='ink' else ('RdBu_r' if corr else 'viridis')
        ax.imshow(mat,aspect='auto',cmap=cmap,vmin=-1 if corr else None,vmax=1 if corr else None)
        ax.set_xticks(np.arange(len(data)),labels=p.names)
        ax.set_yticks(np.arange(len(mat)),labels=p.names if corr else labels)
        for (i,j),value in np.ndenumerate(mat):
            if not np.isfinite(value):continue
            r,g,b,_=ax.images[0].to_rgba(value)
            ax.text(j,i,f'{value:.{p.decimals}f}',ha='center',va='center',color='white' if .3*r+.6*g+.1*b<.53 else '#111')
    else:
        pos=np.arange(len(y))
        positive=np.zeros(len(y));negative=positive.copy()
        if p.kind!='line' and len(y)>40:raise ValueError('分组或堆叠图最多 40 行，请先汇总')
        if p.kind=='stacked' and not np.isfinite(data).all():raise ValueError('堆叠图需完整数值，不能把缺失当作零')
        for i,v in enumerate(data):
            opts=dict(label=p.names[i],color=colors[i])
            if p.kind=='line':
                x=np.array(p.x,dtype=float) if p.x else pos
                if not (np.isfinite(v)&np.isfinite(x)).any():raise ValueError('缺少成对有效数值')
                ax.plot(x,v,lw=sheet.stroke,marker='os^DvP'[i] if len(v)<=50 else None,
                        linestyle=['-', '--', '-.', ':', (0,(5,1,1,1)), (0,(3,1,1,1,1,1))][i],
                        markersize=3,**opts)
                if p.x and np.isfinite(x).all() and np.all(x==np.floor(x)) and len(x)<=9:
                    ax.set_xticks(np.unique(x))
            elif p.kind=='grouped':
                width=.8/len(data)
                ax.bar(pos+(i-(len(data)-1)/2)*width,v,width,**opts)
            else:
                ax.bar(pos,v,.72,bottom=np.where(v>=0,positive,negative),**opts)
                positive+=np.maximum(0,v);negative+=np.minimum(0,v)
        if p.kind!='line' or not p.x:
            step=max(1,math.ceil(len(y)/9)) if p.kind=='line' else 1
            ax.set_xticks(pos[::step],labels=labels[::step])
        if len(data)>1:ax.legend(frameon=False,fontsize=size*.95,loc='upper center',bbox_to_anchor=(.5,-.21 if p.xlabel else -.105),ncol=min(len(data),3))
    if p.lower is not None or p.upper is not None:
        if p.kind in ('matrix','correlation'):raise ValueError('矩阵不支持数轴范围')
        horizontal=p.kind=='bars'
        axis=ax.get_xlim() if horizontal else ax.get_ylim()
        lo=axis[0] if p.lower is None else p.lower
        hi=axis[1] if p.upper is None else p.upper
        if hi<=lo:raise ValueError('请检查坐标范围')
        if p.kind in ('bars','grouped','stacked','histogram') and not lo<=0<=hi:
            raise ValueError('柱形图的数轴应包含零')
        (ax.set_xlim if horizontal else ax.set_ylim)(lo,hi)


def panel_image(store, asset_id, shared):
    asset=store.get_asset(asset_id,'map.png')
    if not asset or asset[1]!='image/png':raise ValueError('未找到地图 PNG，请重新选择历史成图')
    img=Image.open(io.BytesIO(asset[0]))
    if img.width*img.height>20_000_000:raise ValueError('地图过大')
    if shared is not None:
        item=store.get_artifact(asset_id)
        legend=item[0].get('metadata',{}).get('canvas',{}).get('panel_legend') if item else None
        if not legend:raise ValueError('请用新版论文模式生成图外下方分类图例或不透明连续色带。')
        top,bottom=[round(f*img.height) for f in legend['band']]
        if not 0<top<bottom<img.height:raise ValueError('图例边界无效')
        key=(legend['title'],legend['entries'])
        if shared and shared[0]!=key:raise ValueError('各图的图例标题、分级、类别或配色不一致，或连续图的范围、投影、单位不同，不能合并。')
        shared.append(key)
        cropped=Image.new('RGB',(img.width,img.height-(bottom-top)),'white')
        cropped.paste(img.crop((0,0,img.width,top)))
        cropped.paste(img.crop((0,bottom,img.width,img.height)),(0,top))
        img.close()
        img=cropped
    return img


def sheet_fonts(fig,sheet):
    from .layout import apply_font

    from matplotlib.text import Text
    from matplotlib.font_manager import FontProperties,findfont
    apply_font(fig)
    if sheet.family=='serif':
        for label in fig.findobj(match=Text):
            if label.get_text().isascii():
                prop=label.get_fontproperties().copy()
                prop.set_file(findfont('DejaVu Serif'))
                label.set_fontproperties(prop)


def render(sheet,store):
    from .layout import LOCK, rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    n=len(sheet.panels)
    cols=min(n,sheet.columns)
    rows=math.ceil(n/cols)
    if sheet.height/rows<38 or sheet.width/cols<48:
        raise ValueError('子图过小，请增大图幅或减少列数')
    with LOCK,rc_context({'font.size':sheet.font,'axes.unicode_minus':False,
                          'text.usetex':False,'text.parse_math':False,'svg.fonttype':'path',
                          'axes.titleweight':'bold','axes.titlepad':7,'axes.formatter.useoffset':False}):
        fig=Figure(figsize=(sheet.width/25.4,sheet.height/25.4),dpi=sheet.dpi,layout='constrained')
        FigureCanvasAgg(fig)
        try:
            shared=[] if sheet.shared else None
            for i,p in enumerate(sheet.panels):
                ax=fig.add_subplot(rows,cols,i+1)
                ax.set_title((f'({chr(97+i)})  ' if n>1 else '')+p.title,loc='left',fontsize=sheet.font+1)
                if p.kind=='map':
                    with panel_image(store,p.asset,shared) as img:
                        img.thumbnail((math.ceil(fig.bbox.width/cols),math.ceil(fig.bbox.height/rows)))
                        ax.imshow(np.asarray(img),interpolation='antialiased')
                    ax.set_axis_off()
                else:plot(ax,p,sheet)
            if shared is not None:
                if len(shared)<2:raise ValueError('请选择至少两张分类地图')
                from matplotlib.patches import Patch
                title,entries=shared[0]
                if isinstance(entries,dict) and entries.get('kind')=='continuous':
                    from matplotlib import colormaps
                    from matplotlib.cm import ScalarMappable
                    from matplotlib.colors import ListedColormap, Normalize
                    lo,hi=entries['limits']
                    ramp=ListedColormap(colormaps[entries['cmap']](np.linspace(0,1,256)**(1/entries['gamma'])))
                    axes=[ax for ax,p in zip(fig.axes,sheet.panels) if p.kind=='map']
                    bar=fig.colorbar(ScalarMappable(norm=Normalize(lo,hi),cmap=ramp),ax=axes,
                                     location='bottom',fraction=.08,pad=.04,shrink=.68,aspect=36)
                    bar.set_ticks(np.linspace(lo,hi,5))
                    bar.set_label(title)
                else:
                    handles=[Patch(facecolor=color,edgecolor=edge,label=label) for label,color,edge in entries]
                    for cols_legend in range(min(6,len(handles)),0,-1):
                        leg=fig.legend(handles=handles,loc='outside lower center',ncols=cols_legend,
                                       title=title,frameon=False,columnspacing=1.3,handlelength=1.5)
                        sheet_fonts(fig,sheet)
                        if leg.get_window_extent(fig.canvas.get_renderer()).width<fig.bbox.width*.97:break
                        leg.remove()
                    else:raise ValueError('共享图例过宽，请缩短标签')
            sheet_fonts(fig,sheet)
            fig.canvas.draw()
            sheet_fonts(fig,sheet)
            fig.canvas.draw()
            fig.set_layout_engine('none')
            renderer=fig.canvas.get_renderer()
            occupied=[legend.get_window_extent(renderer) for legend in fig.legends]
            for ax in fig.axes:
                bb=ax.get_tightbbox(renderer)
                if bb.x0<0 or bb.y0<0 or bb.x1>fig.bbox.width or bb.y1>fig.bbox.height or any(bb.overlaps(b) for b in occupied):
                    raise ValueError('子图文字越界或互相覆盖，请增大画布或缩短标题')
                occupied.append(bb)
                if ax.axison:
                    for labels in [ax.get_xticklabels(),ax.get_yticklabels(),ax.texts]:
                        boxes=[v.get_window_extent(renderer) for v in labels if v.get_visible() and v.get_text()]
                        if any(a.overlaps(b) for j,a in enumerate(boxes) for b in boxes[:j]):
                            raise ValueError('标签太密，请减少显示项、缩短标签或增大图幅')
            buf=io.BytesIO()
            options={'pil_kwargs':{'compression':'tiff_lzw'}} if sheet.fmt=='tiff' else {}
            fig.savefig(buf,format=sheet.fmt,dpi=sheet.dpi,**options)
            if buf.tell()>32*1024**2:raise ValueError('文件超过 32 MiB，请降低分辨率')
            return buf.getvalue()
        finally:
            fig.clear()


@router.post('/v1/figures')
def figure(sheet:Sheet,store:Store=Depends(get_store)):
    try:
        return Response(render(sheet,store),media_type=MEDIA[sheet.fmt])
    except (ValueError,OverflowError,np.linalg.LinAlgError) as exc:
        raise HTTPException(422,str(exc)) from exc
