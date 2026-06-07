from ..protocols.tr069 import AcsDevice

def get_parameter_value(acs: AcsDevice, params: str) -> str:
    # acs.gpv()                      # WRONG — gpv lives on the capability, not the device root
    return acs.tr_069_server.gpv()   # RIGHT — reach the capability through its named attribute
