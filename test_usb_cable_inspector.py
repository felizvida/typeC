import unittest

import usb_cable_inspector as inspector


class IoregParsingTests(unittest.TestCase):
    def test_nested_ioreg_objects_parse_with_multiple_pipes(self):
        text = """
+-o Root  <class IORegistryEntry, id 0x1>
  | {
  |   "Name" = "root"
  | }
  | 
  +-o USB3.0 Hub@01200000  <class IOUSBHostDevice, id 0x2>
  | | {
  | |   "locationID" = 18874368
  | |   "USB Product Name" = "USB3.0 Hub"
  | |   "Device Speed" = 3
  | | }
  | | 
  | +-o USB 10/100/1000 LAN@01243300  <class IOUSBHostDevice, id 0x3>
  |     {
  |       "locationID" = 19149568
  |       "USB Product Name" = "USB 10/100/1000 LAN"
  |       "Device Speed" = 3
  |     }
"""
        objects = inspector.parse_ioreg_objects(text)
        devices = [obj for obj in objects if obj.class_name == "IOUSBHostDevice"]

        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0].properties["USB Product Name"], "USB3.0 Hub")
        self.assertEqual(devices[1].properties["locationID"], 19149568)

    def test_extract_vdos_from_metadata(self):
        raw = '{"Product ID"=259,"Vendor ID"=8457,"VDO Count"=4,"bcdDevice"=1,"VDOs"=(<0921006c>,<8a030000>,<01000301>,<39000000>)}'
        self.assertEqual(
            inspector.extract_vdos(raw),
            ["0x0921006c", "0x8a030000", "0x01000301", "0x39000000"],
        )
        self.assertEqual(inspector.extract_metadata_int(raw, "Vendor ID"), 8457)

    def test_extract_power_source_options(self):
        raw = '[{"Max Current (mA)"=1500,"Max Power (mW)"=7500,"UUID"="abc","Voltage (mV)"=5000,"Class"="IOPortFeaturePowerSourceOptionFixed"}]'
        options = inspector.extract_power_source_options(raw)

        self.assertEqual(options[0]["max_current_ma"], 1500)
        self.assertEqual(options[0]["max_power_mw"], 7500)
        self.assertEqual(options[0]["voltage_mv"], 5000)
        self.assertEqual(options[0]["class"], "IOPortFeaturePowerSourceOptionFixed")

    def test_location_id_to_port_number(self):
        self.assertEqual(inspector.port_number_from_location_id(0x00100000), 1)
        self.assertEqual(inspector.port_number_from_location_id(0x01243300), 2)
        self.assertEqual(inspector.port_number_from_location_id(0x02200000), 3)

    def test_noisy_system_profiler_usb_warning_is_filtered(self):
        stderr = "\n".join(
            [
                "SPUSBDevice: IOCreatePlugInInterfaceForService failed 0xe00002be",
                "real warning",
            ]
        )
        self.assertEqual(inspector.filter_system_profiler_warnings(stderr), ["real warning"])


if __name__ == "__main__":
    unittest.main()
