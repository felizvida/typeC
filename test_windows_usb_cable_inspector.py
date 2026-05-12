import unittest

import windows_usb_cable_inspector as inspector


class WindowsUsbInspectorHelperTests(unittest.TestCase):
    def test_normalize_device_path_from_kernel_symbolic_name(self):
        self.assertEqual(
            inspector.normalize_device_path(r"\??\USB#ROOT_HUB30#abc"),
            r"\\.\USB#ROOT_HUB30#abc",
        )

    def test_parse_pnp_usb_identity(self):
        identity = inspector.parse_pnp_usb_identity(r"USB\VID_0BDA&PID_8153\001000001")

        self.assertEqual(identity["vendor_id"], "0x0bda")
        self.assertEqual(identity["product_id"], "0x8153")
        self.assertEqual(identity["serial"], "001000001")

    def test_decode_speed_uses_v2_superspeed_flags(self):
        speed = inspector.decode_speed(2, 0x1)

        self.assertEqual(speed["name"], "SuperSpeed")
        self.assertEqual(speed["rate"], "5 Gb/s or faster")

    def test_decode_speed_uses_superspeed_plus_flags(self):
        speed = inspector.decode_speed(2, 0x4)

        self.assertEqual(speed["name"], "SuperSpeedPlus or higher")
        self.assertEqual(speed["rate"], "10 Gb/s or faster")

    def test_assess_capacity_reports_observed_fastest_link(self):
        connections = [
            {
                "connected": True,
                "host_controller": "HCD0",
                "port_number": 1,
                "speed": {"name": "High Speed", "rate": "480 Mb/s", "code": 2},
                "pnp": {"name": "Slow device"},
            },
            {
                "connected": True,
                "host_controller": "HCD1",
                "port_number": 2,
                "speed": {
                    "name": "SuperSpeedPlus or higher",
                    "rate": "10 Gb/s or faster",
                    "code": "superspeed_plus_or_higher",
                },
                "pnp": {"name": "Fast device"},
            },
        ]

        assessment = inspector.assess_capacity(connections, [])

        self.assertEqual(
            assessment["observed_fastest_usb_link"]["pnp"]["name"],
            "Fast device",
        )
        self.assertIn("10 Gb/s or faster", assessment["signals"][0])


if __name__ == "__main__":
    unittest.main()
