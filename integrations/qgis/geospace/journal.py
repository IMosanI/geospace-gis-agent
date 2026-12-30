"""Native millimetre layouts. Never save over a user's project or accept input paths."""
import base64
import math
from pathlib import Path
import tempfile

from qgis.PyQt.QtCore import QBuffer, QIODevice
from qgis.PyQt.QtGui import QColor, QFont
from qgis.core import (Qgis, QgsLayoutItemMapOverview, QgsLayoutExporter, QgsLayoutItemLabel,
    QgsLayoutItemLegend, QgsLayoutItemMap, QgsLayoutItemMapGrid, QgsLayoutItemPicture,
    QgsLayoutItemScaleBar, QgsLayoutPoint, QgsLayoutSize, QgsLegendStyle, QgsPrintLayout,
    QgsProject, QgsReadWriteContext, QgsRectangle, QgsCoordinateTransform,
    QgsCoordinateReferenceSystem, QgsVectorLayer, QgsCategorizedSymbolRenderer)


def binary(data):
    if not data or len(data)>32*1024*1024:
        raise ValueError('Empty export or file exceeds 32 MiB')
    return {'file':base64.b64encode(data).decode('ascii')}


def image_bytes(img):
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not img.save(buf,'PNG'):
        raise ValueError('Could not render PNG')
    return binary(bytes(buf.data()))


def nice_step(n):
    power = 10**math.floor(math.log10(n))
    return max(v*power for v in (1,2,5) if v*power<=n)


def signature(layer):
    if not isinstance(layer,QgsVectorLayer):
        return None
    renderer = layer.renderer()
    if isinstance(renderer,QgsCategorizedSymbolRenderer):
        return [(c.value(),c.label(),c.symbol().dump(),c.renderState()) for c in renderer.categories()]
    return None


def check(layout):
    page = layout.pageCollection().pages()[0]
    frame = page.sceneBoundingRect()
    boxes = {}
    errors = []
    for item in layout.items():
        if not hasattr(item,'id') or not item.id() or item is page:
            continue
        box = item.sceneBoundingRect()
        if isinstance(item,QgsLayoutItemMap):
            # QGIS pads sceneBoundingRect on every side for possible grid
            # annotations. Our grid labels only the left and bottom gutters.
            margin = 5 if item.grid().enabled() else .3
            box = item.mapRectToScene(item.rect()).adjusted(-margin,-.3,.3,margin)
        if not frame.contains(box):
            errors.append(item.id()+' outside page')
        for name,other in boxes.items():
            if box.intersects(other):
                errors.append(item.id()+' overlaps '+name)
        boxes[item.id()] = box
    return {'ok':not errors,'issues':errors,'items':len(boxes)}


def build(project,args):
    panels = args['panels']
    n = len(panels)
    if not 1<=n<=6:
        raise ValueError('Supply 1–6 panels')
    cols = min(n,int(args.get('columns',2)))
    if cols not in (1,2,3):
        raise ValueError('Invalid column count')
    rows = math.ceil(n/cols)
    w = float(args.get('width',85 if n==1 else 180))
    h = float(args.get('height',rows*73+17))
    if not (70<=w<=420 and 60<=h<=420):
        raise ValueError('Invalid page dimensions')
    layers = [project.mapLayer(p['layer_id']) for p in panels]
    if any(not l or not l.isValid() or not l.crs().isValid() for l in layers):
        raise ValueError('Missing layer or CRS')
    legend = args.get('legend',True)
    if legend and len(set(l.id() for l in layers))>1:
        key = signature(layers[0])
        if not key or any(signature(l)!=key for l in layers[1:]):
            raise ValueError('Shared legend requires matching categorized symbols. Align categories or set legend=false.')
    crs = layers[0].crs()
    extent = QgsRectangle()
    for layer in layers:
        bounds = QgsCoordinateTransform(layer.crs(),crs,project).transformBoundingBox(layer.extent())
        extent.combineExtentWith(bounds)
    if 'extent' in args:
        extent = QgsRectangle(*args['extent'])
    if extent.isEmpty() or not extent.isFinite():
        raise ValueError('Provide a nonempty extent in first layer CRS')
    extent.scale(1.04)
    layout = QgsPrintLayout(project)
    layout.initializeDefaults()
    layout.setName(args['name'])
    layout.pageCollection().pages()[0].setPageSize(QgsLayoutSize(w,h))
    font = QFont('Hiragino Sans GB',8)

    def put(item,key,x,y,width,height):
        layout.addLayoutItem(item)
        item.setId(key)
        item.attemptResize(QgsLayoutSize(width,height))
        item.attemptMove(QgsLayoutPoint(x,y))
        return item

    def text(key,title,x,y,max_width):
        if '[%' in title or len(title)>90:
            raise ValueError('Use short plain titles')
        item = QgsLayoutItemLabel(layout)
        item.setFont(font)
        item.setText(title)
        put(item,key,x,y,1,1)
        item.adjustSizeToText()
        item.attemptMove(QgsLayoutPoint(x,y))
        if item.rect().width()>max_width or item.rect().height()>7:
            raise ValueError(key+': shorten title or enlarge page')

    top = 4
    if args.get('title'):
        text('Heading',args['title'],4,2,w-8)
        top += 8
    foot = 17 if legend else 4
    if args.get('source'):
        text('Source',args['source'],4,h-7,w-8)
        foot += 7
    if args.get('inset'):
        foot += 31
    cw,ch = (w-4)/cols,(h-top-foot)/rows
    grid = args.get('grid',True)
    mw,mh = cw-(11 if grid else 5),ch-(17 if grid else 12)
    if mw<55 or mh<24:
        raise ValueError('Increase canvas size or reduce columns')
    maps = []
    for i,(panel,layer) in enumerate(zip(panels,layers)):
        x = 2+cw*(i%cols)+(7 if grid else 2)
        y = top+ch*(i//cols)
        key = chr(97+i)
        title = (f'({key})  ' if n>1 else '')+panel.get('title','')
        if title:
            text('Title '+key,title,x,y+1,mw-33)
        m = put(QgsLayoutItemMap(layout),'Map '+key,x,y+9,mw,mh)
        m.setCrs(crs)
        m.setLayers([layer])
        m.setKeepLayerSet(True)
        m.storeCurrentLayerStyles()
        m.setKeepLayerStyles(True)
        m.zoomToExtent(extent)
        m.setFrameEnabled(True)
        maps.append(m)
        m.grid().setEnabled(grid)
        if grid:
            g = m.grid()
            ll = QgsCoordinateReferenceSystem('EPSG:4326')
            g.setCrs(ll)
            box = QgsCoordinateTransform(crs,ll,project).transformBoundingBox(m.extent())
            dx,dy = nice_step(box.width()/2),nice_step(box.height()/1.6)
            g.setIntervalX(dx)
            g.setIntervalY(dy)
            g.setGridLineWidth(.09)
            g.setGridLineColor(QColor(56,78,95,65))
            g.setAnnotationEnabled(True)
            g.setAnnotationFont(QFont('Arial',7))
            g.setAnnotationPrecision(max(0,-math.floor(math.log10(min(dx,dy)))))
            g.setAnnotationFormat(g.AnnotationFormat.DecimalWithSuffix)
            for side in (g.BorderSide.Top,g.BorderSide.Right):
                g.setAnnotationDisplay(g.DisplayMode.HideAll,side)
            g.setAnnotationDirection(g.AnnotationDirection.Vertical,g.BorderSide.Left)
            g.setAnnotationFrameDistance(1)
            m.updateBoundingRect()
        if args.get('north',True):
            arrow = QgsLayoutItemPicture(layout)
            svg = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 28" width="20" height="28">'
                   b'<path d="M7 7V1L13 7V1" fill="none" stroke="#192936" stroke-width="1.4"/>'
                   b'<path d="M10 10L4 26L10 22L16 26Z" fill="#192936"/>'
                   b'<path d="M10 13V21L14 24Z" fill="white"/></svg>')
            arrow.setPicturePath('base64:'+base64.b64encode(svg).decode('ascii'))
            arrow.setLinkedMap(m)
            arrow.setNorthMode(arrow.NorthMode.TrueNorth)
            put(arrow,'North '+key,x+mw-6,y,6,7)
        if args.get('scale',True):
            bar = QgsLayoutItemScaleBar(layout)
            bar.setLinkedMap(m)
            bar.setStyle('Single Box')
            metres = nice_step(m.scale()*.008)
            km = metres>=1000
            bar.setUnits(Qgis.DistanceUnit.Kilometers if km else Qgis.DistanceUnit.Meters)
            bar.setUnitLabel('km' if km else 'm')
            bar.setNumberOfSegmentsLeft(0)
            bar.setNumberOfSegments(2)
            bar.setUnitsPerSegment(metres/1000 if km else metres)
            bar.setHeight(.9)
            bar.setLabelBarSpace(.4)
            bar.setBoxContentSpace(.2)
            bar.setFont(QFont('Arial',7))
            put(bar,'Scale '+key,x+mw-31,y,.1,.1)
            bar.attemptMove(QgsLayoutPoint(x+mw-9-bar.rect().width(),y))
    if args.get('inset'):
        spec = args['inset']
        base = project.mapLayer(spec['layer_id'])
        if not base or not base.crs().isValid():
            raise ValueError('Inset requires a valid overview layer')
        inset = put(QgsLayoutItemMap(layout),'Inset',5,h-foot+1,42,27)
        inset.setCrs(base.crs())
        inset.setLayers([base])
        inset.setKeepLayerSet(True)
        inset.storeCurrentLayerStyles()
        inset.setKeepLayerStyles(True)
        context = QgsRectangle(base.extent())
        context.scale(1.1)
        inset.zoomToExtent(context)
        inset.grid().setEnabled(False)
        inset.setFrameEnabled(True)
        overview = QgsLayoutItemMapOverview('Study area',inset)
        overview.setLinkedMap(maps[0])
        inset.overviews().addOverview(overview)
        if spec.get('title'):
            text('Inset title',spec['title'],50,h-foot+11,w-53)
        foot -= 31
    if legend:
        leg = QgsLayoutItemLegend(layout)
        leg.setTitle('')
        leg.setLinkedMap(maps[0])
        leg.setAutoUpdateModel(False)
        root = leg.model().rootGroup()
        root.removeAllChildren()
        node = root.addLayer(layers[0])
        node.setCustomProperty('legend/title-style','hidden')
        leg.setStyleFont(QgsLegendStyle.Style.SymbolLabel,font)
        leg.setColumnCount(max(1,int(w/24)))
        leg.setSplitLayer(True)
        leg.setColumnSpace(3)
        leg.setBoxSpace(.5)
        leg.setSymbolHeight(3)
        leg.setSymbolWidth(6)
        put(leg,'Legend',2,h-foot+1,1,1)
        QgsLayoutExporter(layout).renderPageToImage(0,dpi=96)
        leg.adjustBoxSize()
        leg.attemptMove(QgsLayoutPoint((w-leg.rect().width())/2,h-foot+1))
    return layout


def layout_command(bridge,args):
    project = QgsProject.instance()
    manager = project.layoutManager()
    name = args.get('name','').strip()
    if not name or len(name)>80 or '[%' in name:
        raise ValueError('Supply a short layout name')
    args['name'] = name
    action = args['operation']
    layout = manager.layoutByName(name)
    if action=='create':
        if layout:
            raise ValueError('Layout exists. Choose a new name.')
        layout = build(project,args)
        result = check(layout)
        if not result['ok']:
            raise ValueError('; '.join(result['issues']))
        if not manager.addLayout(layout):
            raise ValueError('Unable to register layout')
        bridge.layouts[name] = layout
        return {'name':name,**result}
    if layout is None or layout is not bridge.layouts.get(name):
        raise ValueError('Choose a layout created in this MCP session')
    qa = check(layout)
    if action=='check':
        return qa
    if action=='open':
        bridge.plugin.iface.openLayoutDesigner(layout)
        return {'opened':name}
    if action not in ('preview','export') or not qa['ok']:
        raise ValueError('Check layout before export: '+str(qa))
    fmt = 'png' if action=='preview' else args['format']
    dpi = 120 if action=='preview' else args.get('dpi',300)
    size = layout.pageCollection().pages()[0].pageSize()
    if dpi not in (120,300,600) or size.width()*size.height()*(dpi/25.4)**2>32000000:
        raise ValueError('Invalid DPI or page exceeds 32 MP')
    exporter = QgsLayoutExporter(layout)
    if fmt=='png':
        return image_bytes(exporter.renderPageToImage(0,dpi=dpi))
    if fmt not in ('pdf','svg','qpt'):
        raise ValueError('Choose PDF, PNG, SVG or QPT')
    with tempfile.TemporaryDirectory() as directory:
        file = Path(directory)/('page.'+fmt)
        if fmt=='qpt':
            if not layout.saveAsTemplate(str(file),QgsReadWriteContext()):
                raise ValueError('Template export failed')
        else:
            pdf = fmt=='pdf'
            opts = exporter.PdfExportSettings() if pdf else exporter.SvgExportSettings()
            opts.dpi = dpi
            export = exporter.exportToPdf if pdf else exporter.exportToSvg
            if export(str(file),opts)!=exporter.Success:
                raise ValueError('Native layout export failed')
        return binary(file.read_bytes())
