from .protocols.tr069 import _P_Tr069server

# --- capability implementations (concrete, vendor-specific) ---
# The implementation classes conform to _P_Tr069server purely by SHAPE — they never
# inherit it (exactly as in §2). The route namespaces below declare each slot as the
# protocol type (the one place this file names it), and THAT is what lets the checker
# verify the impl fits: give _Tr069ServerImpl a wrong return type and pyright fails here.
class _Tr069ServerImpl:
    def gpv(self) -> str: return "GPV response from Tr069ServerImpl"
    def spv(self) -> None: ...

class _Tr069ServerImplGUI(_Tr069ServerImpl): ...   # same capability, via the GUI
class _Tr069ServerImplAPI(_Tr069ServerImpl): ...   # same capability, via the API

# --- route sub-namespaces: each declares its capability slots as the protocol ---
class _Gui:
    def __init__(self):
        self.tr_069_server: _P_Tr069server = _Tr069ServerImplGUI()

class _Api:
    def __init__(self):
        self.tr_069_server: _P_Tr069server = _Tr069ServerImplAPI()

# --- the driver: assembles the routes and aliases a default one to the root ---
class MySpecialDevice:                 # NOTE: does NOT inherit AcsDevice
    def __init__(self):
        self.gui = _Gui()              # GUI transport ("route")
        self.api = _Api()              # API transport ("route")

        # default-route alias: the device root points at the API route's capability.
        # Assign EXPLICITLY against the typed route holder (self.api), one capability
        # at a time — NOT getattr(self, self.default_route), which the type checker
        # sees as Any and which would silently un-type this root attribute. Production
        # drivers keep a `default_route` class var for discovery but still alias
        # explicitly (architecture-overview.md §8, "Explicit default-route aliasing").
        self.tr_069_server = self.api.tr_069_server
