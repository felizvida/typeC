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

    def test_macos_capacity_summary_prefers_cable_marker(self):
        ports = [
            {
                "port_number": 1,
                "connected": True,
                "description": "Left USB-C",
                "pd_components": [
                    {
                        "kind": "cable_e_marker",
                        "address": "SOP'",
                        "vendor_id": "0x2109",
                        "product_id": "0x0103",
                        "raw_vdos": ["0x0921006c", "0x8a030000", "0x01000301", "0x39000000"],
                    }
                ],
                "usb_devices": [
                    {
                        "name": "External SSD",
                        "usb_speed": {"code": 4, "name": "SuperSpeedPlus", "rate": "10 Gb/s or faster"},
                    }
                ],
                "power_sources": [
                    {
                        "name": "USB-C Power",
                        "options": [{"max_power_mw": 60000, "voltage_mv": 20000, "max_current_ma": 3000}],
                    }
                ],
                "capacity_assessment": {"status": "connected"},
            }
        ]

        summary = inspector.summarize_macos_capacity(ports)

        self.assertEqual(summary["confidence"], "strong")
        self.assertTrue(summary["has_cable_e_marker"])
        self.assertEqual(summary["observed_fastest_usb_link"]["device"]["name"], "External SSD")
        self.assertEqual(summary["observed_best_power_option"]["power_option"]["max_power_mw"], 60000)

    def test_macos_capacity_summary_reports_empty_state(self):
        summary = inspector.summarize_macos_capacity([])

        self.assertEqual(summary["confidence"], "none")
        self.assertFalse(summary["has_cable_e_marker"])
        self.assertIn("No active USB-C connection", summary["signals"][0])

    def test_macos_capacity_summary_distinguishes_connection_from_hidden_cable_identity(self):
        summary = inspector.summarize_macos_capacity(
            [
                {
                    "port_number": 1,
                    "connected": True,
                    "description": "Left USB-C",
                    "pd_components": [{"kind": "connected_partner", "address": "SOP"}],
                    "usb_devices": [
                        {
                            "name": "Phone",
                            "usb_speed": {"code": 2, "name": "High Speed", "rate": "480 Mb/s"},
                        }
                    ],
                    "power_sources": [],
                    "capacity_assessment": {"status": "connected"},
                }
            ]
        )

        self.assertEqual(summary["confidence"], "medium")
        self.assertIn("cable identity is not exposed", " ".join(summary["signals"]))


if __name__ == "__main__":
    unittest.main()
