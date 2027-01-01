"""Read ordinary tables without assuming that numeric columns are coordinates."""
import io
import math
import re
from collections import defaultdict
from pathlib import PurePosixPath
from zipfile import ZipFile

from pyproj import Transformer
from .csv_points import CsvOptions, read
from .data import MAX_FEATURES
from .registry import ToolError


def excel(blob, ext, sheet):
    if ext == '.xlsx':
        from openpyxl import load_workbook
        with ZipFile(io.BytesIO(blob)) as z:
            if len(z.infolist())>2000 or sum(x.file_size for x in z.infolist()) > 64*1024**2:
                raise ToolError('工作簿解压后过大，请拆分',413)
        book=load_workbook(io.BytesIO(blob),read_only=True,data_only=True,keep_links=False)
        try:
            names=book.sheetnames
            ws=book[sheet or names[0]]
            if (ws.max_row or 0)>100001 or (ws.max_column or 0)>256:
                raise ToolError('工作表超过 10 万行或 256 列，请拆分')
            rows=[]
            for row in ws.iter_rows(values_only=True):
                if len(rows)>100000 or len(row)>256 or (len(rows)+1)*len(row)>2_000_000:
                    raise ToolError('工作表过大，请先按区域拆分')
                rows.append(list(row))
        finally:
            book.close()
    else:
        import xlrd
        book=xlrd.open_workbook(file_contents=blob,on_demand=True)
        try:
            names=book.sheet_names()
            ws=book.sheet_by_name(sheet or names[0])
            if ws.nrows*ws.ncols>2_000_000:
                raise ToolError('工作表过大，请先按区域拆分')
            rows=[ws.row_values(i) for i in range(ws.nrows)]
        finally:
            book.release_resources()
    if not rows:
        raise ToolError('工作表为空')
    return names,rows[0],rows[1:]


def cell(v):
    if v is None or isinstance(v,str) and not v.strip():
        return None
    if isinstance(v,float) and not math.isfinite(v):
        raise ToolError('表格包含非有限数值')
    if isinstance(v,float) and v.is_integer():
        v=int(v)
    if isinstance(v,int) and abs(v)>=2**53:
        return str(v)
    return v if isinstance(v,(str,int,float)) else str(v)


def table(path,blob,req):
    ext=PurePosixPath(path).suffix.lower()
    sheets=[]
    if ext=='.csv':
        fields,raw=read(blob,CsvOptions(encoding=req.encoding,delimiter=req.delimiter))
        rows=[row for _,row in raw]
    elif ext in ('.xlsx','.xls'):
        try:
            sheets,fields,rows=excel(blob,ext,req.sheet)
        except ToolError:
            raise
        except Exception:
            raise ToolError('无法读取 Excel，请检查表名、文件格式与加密状态') from None
    else:
        raise ToolError('请选择 CSV、XLS 或 XLSX 表格')
    fields=[str(v).strip() if v is not None else '' for v in fields]
    if not fields or any(not f or len(f)>200 for f in fields) or len(set(fields))!=len(fields):
        raise ToolError('首行必须是完整且不重复的字段名')
    if any(len(row)!=len(fields) for row in rows):
        raise ToolError('存在列数不一致的行，请检查分隔符和表头')
    rows=[[cell(v) for v in row] for row in rows if any(v not in (None,'') for v in row)]
    if not rows:
        raise ToolError('表格缺少数据行')
    columns=[]
    for j,key in enumerate(fields):
        values=[row[j] for row in rows if row[j] is not None]
        numeric=bool(values) and all(re.fullmatch(r'[+-]?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][-+]?\d+)?',str(v).strip()) and
            len(str(v).strip())<=20 and math.isfinite(float(v)) and abs(float(v))<2**53 for v in values)
        if numeric:
            for row in rows:
                if row[j] is not None:
                    row[j]=cell(float(row[j]))
        columns.append(dict(name=key,type='数值' if numeric else '文本',nulls=len(rows)-len(values),
                            duplicates=len(values)-len(set(values))))
    return dict(fields=fields,columns=columns,sheets=sheets,sheet=req.sheet or next(iter(sheets),None),
                count=len(rows),preview=rows[:10]),[dict(zip(fields,row)) for row in rows]


def points(rows,req):
    if not req.source_crs or req.x==req.y or req.x not in rows[0] or req.y not in rows[0]:
        raise ToolError('请选择两个不同的坐标字段并指定源坐标系')
    if len(rows)>MAX_FEATURES:
        raise ToolError('点数量超过图层容量，请拆分表格',413)
    transform=Transformer.from_crs(req.source_crs,'EPSG:4326',always_xy=True)
    result=[]
    for i,r in enumerate(rows,1):
        try:
            x,y=transform.transform(float(r[req.x]),float(r[req.y]),errcheck=True)
            if not (-180<=x<=180 and -90<=y<=90):
                raise ValueError()
        except (TypeError,ValueError,RuntimeError):
            raise ToolError(f'第 {i} 条数据坐标无效，未导入，请检查字段和坐标系') from None
        result.append(dict(type='Feature',id=str(i),properties=r,geometry=dict(type='Point',coordinates=[x,y])))
    return result


def join(rows,collection,req):
    left=collection['features']
    if req.right_key not in rows[0] or not any(req.left_key in (f.get('properties') or {}) for f in left):
        raise ToolError('请核对图层字段和表格连接键')
    def key(v):
        return str(cell(v)).strip() if cell(v) is not None else ''
    index=defaultdict(list)
    for row in rows:
        index[key(row[req.right_key])].append(row)
    nulls=len(index.pop('',[]))
    keys=[key((f.get('properties') or {}).get(req.left_key)) for f in left]
    duplicate=[k for k,v in index.items() if len(v)>1]
    sizes=[len(index.get(k,[])) for k in keys]
    report=dict(matched=sum(bool(n) for n in sizes),unmatched=sizes.count(0),
                left_nulls=keys.count(''),right_nulls=nulls,duplicate_keys=len(duplicate),
                examples=duplicate[:5],expanded_rows=sum(max(1,n) for n in sizes))
    if req.action=='join_preview':
        return report,[]
    if duplicate and req.duplicates=='error':
        raise ToolError(f'表中有 {len(duplicate)} 个重复键，请选择首条或一对多展开')
    names={n for f in left for n in (f.get('properties') or {})}
    fields=[n for n in rows[0] if n!=req.right_key]
    if not fields or any(req.prefix+n in names for n in fields):
        raise ToolError('没有可追加字段或同名字段冲突，请检查前缀')
    output=[]
    for f,k in zip(left,keys):
        matches=index.get(k) or [{}]
        for row in matches[:1] if req.duplicates=='first' else matches:
            if len(output)>=MAX_FEATURES:
                raise ToolError('连接结果超出图层容量，请分批处理',413)
            props={**(f.get('properties') or {}),**{req.prefix+n:row.get(n) for n in fields}}
            out={**f,'properties':props}
            if req.duplicates=='expand':
                out['id']=str(len(output)+1)
            output.append(out)
    return report,output
