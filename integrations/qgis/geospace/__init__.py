def classFactory(iface):
    from .plugin import GeoSpacePlugin
    return GeoSpacePlugin(iface)
