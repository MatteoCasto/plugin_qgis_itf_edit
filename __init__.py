def classFactory(iface):
    from .plugin import ItfEditPlugin
    return ItfEditPlugin(iface)
