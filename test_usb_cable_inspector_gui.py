import unittest

import usb_cable_inspector_gui as gui


class UsbCableInspectorGuiModelTests(unittest.TestCase):
    def test_build_view_model_puts_assessment_first(self):
        snapshot = {
            "timestamp": "2026-05-12T10:00:00-04:00",
            "capacity_summary": {
                "confidence": "medium",
                "connected_port_count": 1,
                "signals": ["Fastest observed USB link: SuperSpeed (5 Gb/s) on port 2 via SSD."],
                "limitations": ["No cable e-marker VDOs were exposed."],
                "recommendation": "Connect an e-marked cable for a guaranteed maximum rating.",
            },
            "ports": [
                {
                    "port_number": 2,
                    "description": "Right USB-C",
                    "connected": True,
                    "active_transports": ["CC", "USB3"],
                    "usb_superspeed_active": True,
                    "capacity_assessment": {
                        "status": "connected",
                        "observed_fastest_usb_link": {
                            "name": "SuperSpeed",
                            "rate": "5 Gb/s",
                            "code": 3,
                        },
                        "signals": ["Fastest enumerated USB device link: SuperSpeed (5 Gb/s)."],
                        "limitations": [],
                    },
                    "pd_components": [],
                    "usb_devices": [],
                    "power_sources": [],
                }
            ],
            "warnings": [],
            "note": "Observed data only.",
        }

        model = gui.build_view_model(snapshot)
        text = gui.format_overall_text(model)

        self.assertEqual(model["headline"], "Connection detected; cable identity hidden")
        self.assertEqual(model["confidence"], "medium")
        self.assertEqual(model["metrics"][2]["value"], "Hidden")
        self.assertEqual(model["ports"][0]["state"], "Connected")
        self.assertIn("SuperSpeed 5 Gb/s", model["ports"][0]["evidence"])
        self.assertIn("cable identity hidden", model["ports"][0]["evidence"])
        self.assertIn("identity hidden", [chip["label"] for chip in model["ports"][0]["chips"]])
        self.assertIn("Recommendation", text)

    def test_capacity_headline_reports_cable_identity(self):
        headline = gui.capacity_headline({"confidence": "strong", "has_cable_e_marker": True})

        self.assertEqual(headline, "Cable identity is visible")

    def test_port_evidence_uses_first_signal_when_no_structured_evidence(self):
        port = {
            "capacity_assessment": {
                "signals": ["No active USB-C connection detected on this port."],
            }
        }

        self.assertEqual(
            gui.port_evidence(port),
            "No active USB-C connection detected on this port.",
        )

    def test_parse_bool_query_values(self):
        self.assertTrue(gui.parse_bool(["1"]))
        self.assertTrue(gui.parse_bool(["true"]))
        self.assertFalse(gui.parse_bool(["0"]))
        self.assertFalse(gui.parse_bool([]))

    def test_default_idle_timeout_only_applies_to_packaged_app(self):
        self.assertEqual(gui.default_idle_timeout_seconds(frozen=False), 0)
        self.assertEqual(gui.default_idle_timeout_seconds(frozen=True), 30 * 60)


if __name__ == "__main__":
    unittest.main()
