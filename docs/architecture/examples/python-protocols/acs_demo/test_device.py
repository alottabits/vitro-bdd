from .protocols.tr069 import AcsDevice
from .operations.tr_069 import get_parameter_value

# Typed against the PROTOCOL — runs against ANY driver that satisfies AcsDevice.
def my_test(acs: AcsDevice):
    assert get_parameter_value(acs=acs, params="Device.DeviceInfo.")

if __name__ == "__main__":
    # A standalone script has no test runner, so it builds a driver to run against.
    # This is the ONLY place the concrete class is named.
    from .my_device import MySpecialDevice
    my_test(acs=MySpecialDevice())     # MySpecialDevice satisfies AcsDevice → accepted
