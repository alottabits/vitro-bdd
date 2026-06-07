from typing import Protocol, runtime_checkable

# (a) a CAPABILITY protocol — "what you can call": one coherent ability
class _P_Tr069server(Protocol):
    def gpv(self) -> str: ...       # get parameter value → returns the value
    def spv(self) -> None: ...      # set parameter value → returns nothing

# (b) a DEVICE protocol — "where to find it": which capabilities a device exposes
# @runtime_checkable so the device manager can isinstance-check the driver at boot.
@runtime_checkable
class AcsDevice(Protocol):
    tr_069_server: _P_Tr069server
