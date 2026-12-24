import unittest
from collections import Counter

import _bootstrap  # noqa: F401
from price_agent.catalog import CATALOG, catalog_counts, get_part
from price_agent.match import match_against_catalog, match_title


def matches(title: str, part_id: str) -> bool:
    return match_title(title, get_part(part_id)).matched


class TestCatalogShape(unittest.TestCase):
    def test_counts_and_unique_ids(self):
        counts = catalog_counts()
        self.assertEqual(sum(counts.values()), len(CATALOG))
        self.assertTrue(150 <= len(CATALOG) <= 220)
        ids = [part.id for part in CATALOG]
        self.assertEqual([i for i, c in Counter(ids).items() if c > 1], [])
        for category in ("ram", "cooler", "psu", "case", "monitor",
                         "mouse", "headset", "keyboard", "chair"):
            self.assertGreater(counts[category], 0, category)

    def test_every_part_has_tokens_queries_conditions(self):
        for part in CATALOG:
            self.assertTrue(part.mandatory, part.id)
            self.assertTrue(part.search_queries, part.id)
            self.assertTrue(part.expected_conditions, part.id)
            self.assertTrue(
                all("Pakistan" in q for q in part.search_queries), part.id)

    def test_starter_parts_still_present(self):
        for part_id in ("i5-4570", "i5-4590", "i5-4690", "gtx-1050-2gb",
                        "gtx-1050-ti-4gb", "rx-570-4gb", "rx-570-8gb",
                        "rx-580-4gb", "rx-580-8gb", "h81-motherboard",
                        "ryzen-5-2600", "ryzen-5-2600x",
                        "rtx-5060-ti-8gb", "rtx-5060-ti-16gb"):
            self.assertIn(part_id, {p.id for p in CATALOG})


class TestRam(unittest.TestCase):
    def test_ddr4_vs_ddr5(self):
        self.assertTrue(matches(
            "Corsair Vengeance 16GB DDR4 3200MHz Desktop RAM",
            "ram-ddr4-16gb-3200"))
        self.assertFalse(matches(
            "Kingston Fury 16GB DDR5 5600MHz RAM", "ram-ddr4-16gb-3200"))
        self.assertTrue(matches(
            "Kingston Fury 16GB DDR5 5600MHz RAM", "ram-ddr5-16gb-5600"))

    def test_ddr5_6000_does_not_match_5600(self):
        # Compact "ddr56000mhz" contains "5600"; MHz-suffixed tokens fix it.
        title = "G.Skill Trident 32GB (2x16GB) DDR5 6000MHz RAM Kit"
        self.assertTrue(matches(title, "ram-ddr5-32gb-kit-2x16-6000"))
        self.assertFalse(matches(title, "ram-ddr5-32gb-kit-2x16-5600"))

    def test_single_vs_kit(self):
        kit = "Corsair Vengeance 16GB (2x8GB) DDR4 3200MHz Kit"
        self.assertTrue(matches(kit, "ram-ddr4-16gb-kit-2x8-3200"))
        self.assertFalse(matches(kit, "ram-ddr4-16gb-3200"))
        single = "Corsair Vengeance 16GB DDR4 3200MHz Desktop RAM"
        self.assertFalse(matches(single, "ram-ddr4-16gb-kit-2x8-3200"))

    def test_laptop_and_ecc_ram_rejected(self):
        self.assertFalse(matches(
            "Samsung 16GB DDR4 3200MHz Laptop SODIMM RAM",
            "ram-ddr4-16gb-3200"))
        self.assertFalse(matches(
            "HP 16GB DDR4 3200MHz ECC Server RAM", "ram-ddr4-16gb-3200"))
        self.assertTrue(matches(
            "Kingston 8GB DDR3 1600MHz Desktop RAM", "ram-ddr3-8gb-1600"))


class TestCoolers(unittest.TestCase):
    def test_pipe_counts_exact(self):
        self.assertTrue(matches(
            "Deepcool 4 Heat Pipe CPU Air Cooler", "cooler-air-4pipe"))
        self.assertFalse(matches(
            "Thermalright 8 Heat Pipes CPU Cooler", "cooler-air-4pipe"))
        self.assertTrue(matches(
            "Thermalright 8 Heat Pipes CPU Cooler", "cooler-air-8pipe"))
        self.assertTrue(matches(
            "Cooler Master 6 Heat Pipe CPU Cooler", "cooler-air-6pipe"))

    def test_aio_never_matches_air(self):
        self.assertFalse(matches(
            "ID-Cooling 240mm AIO Liquid Cooler", "cooler-air-4pipe"))
        self.assertFalse(matches(
            "AIO Liquid CPU Cooler 4 Pipe Radiator", "cooler-air-4pipe"))

    def test_stock_cooler(self):
        self.assertTrue(matches("Intel Stock Cooler LGA1150", "cooler-stock"))
        self.assertFalse(matches(
            "Deepcool 4 Heat Pipe CPU Cooler", "cooler-stock"))


class TestPsu(unittest.TestCase):
    def test_wattage_and_tier_exact(self):
        self.assertTrue(matches(
            "Seasonic Focus 650W 80 Plus Gold PSU", "psu-650w-gold"))
        self.assertFalse(matches(
            "Seasonic Focus 750W 80 Plus Gold PSU", "psu-650w-gold"))
        self.assertFalse(matches(
            "Corsair CV650 650W 80 Plus Bronze Power Supply", "psu-650w-gold"))
        self.assertTrue(matches(
            "Corsair CV650 650W 80 Plus Bronze Power Supply",
            "psu-650w-bronze"))
        self.assertTrue(matches(
            "Corsair HX850 850W 80 Plus Platinum PSU", "psu-850w-platinum"))
        self.assertFalse(matches(
            "Corsair HX850 850W 80 Plus Platinum PSU", "psu-850w-gold"))


class TestExpandedGpus(unittest.TestCase):
    def test_3060_vs_3060_ti(self):
        self.assertTrue(matches("MSI RTX 3060 12GB Ventus", "rtx-3060-12gb"))
        self.assertFalse(matches("MSI RTX 3060 Ti 8GB Ventus", "rtx-3060-12gb"))
        self.assertTrue(matches("MSI RTX 3060 Ti 8GB Ventus", "rtx-3060-ti-8gb"))
        self.assertFalse(matches("MSI RTX 3060 8GB Ventus", "rtx-3060-12gb"))

    def test_rx6600_vs_xt(self):
        self.assertTrue(matches("Sapphire RX 6600 8GB Pulse", "rx-6600-8gb"))
        self.assertFalse(matches("Sapphire RX 6600 XT 8GB Pulse", "rx-6600-8gb"))
        self.assertTrue(matches("Sapphire RX 6600 XT 8GB Pulse", "rx-6600-xt-8gb"))

    def test_super_and_xtx_confusion(self):
        self.assertFalse(matches("Asus RTX 2070 Super 8GB", "rtx-2070-8gb"))
        self.assertTrue(matches("Asus RTX 2070 Super 8GB", "rtx-2070-super-8gb"))
        self.assertFalse(matches("XFX RX 7900 XTX 24GB", "rx-7900-xt-20gb"))
        self.assertTrue(matches("XFX RX 7900 XTX 24GB", "rx-7900-xtx-24gb"))
        self.assertTrue(matches("Gigabyte GTX 1060 6GB Gaming", "gtx-1060-6gb"))
        self.assertFalse(matches("Gigabyte GTX 1060 3GB", "gtx-1060-6gb"))


class TestCasesMonitors(unittest.TestCase):
    def test_matx_gaming_vs_atx_gaming(self):
        title = "Thunder Micro ATX Gaming Case RGB Tempered Glass"
        self.assertTrue(matches(title, "case-matx-gaming"))
        self.assertFalse(matches(title, "case-atx-gaming"))
        self.assertFalse(matches(title, "case-matx-stock"))
        self.assertTrue(matches(
            "Antec ATX Gaming Case RGB", "case-atx-gaming"))
        self.assertTrue(matches("Plain ATX Casing Office", "case-atx-stock"))
        self.assertFalse(matches(
            "Antec ATX Gaming Case RGB", "case-atx-stock"))

    def test_monitor_size_res_hz_exact(self):
        title = "MSI 27 Inch 1440p 144Hz Gaming Monitor IPS"
        self.assertTrue(matches(title, "monitor-27in-1440p-144hz"))
        self.assertFalse(matches(
            "MSI 27 Inch 1080p 144Hz Gaming Monitor",
            "monitor-27in-1440p-144hz"))
        self.assertFalse(matches(
            "MSI 24 Inch 1440p 144Hz Gaming Monitor",
            "monitor-27in-1440p-144hz"))
        self.assertFalse(matches(
            "Samsung 27 Inch 1440p 60Hz Monitor", "monitor-27in-1440p-144hz"))
        self.assertFalse(matches(
            "TCL 32 Inch 4K 60Hz Smart TV", "monitor-32in-4k-60hz"))


class TestPeripherals(unittest.TestCase):
    def test_mouse_g502_vs_g402(self):
        self.assertTrue(matches(
            "Logitech G502 Hero Gaming Mouse", "mouse-logitech-g502-hero"))
        self.assertFalse(matches(
            "Logitech G402 Gaming Mouse", "mouse-logitech-g502-hero"))
        self.assertTrue(matches(
            "Logitech G402 Gaming Mouse", "mouse-logitech-g402"))
        self.assertFalse(matches(
            "Logitech G502 Lightspeed Wireless Gaming Mouse",
            "mouse-logitech-g502-hero"))

    def test_headset_exact_models(self):
        self.assertTrue(matches(
            "SteelSeries Arctis Nova 7 Wireless Gaming Headset",
            "headset-steelseries-arctis-nova-7"))
        self.assertFalse(matches(
            "SteelSeries Arctis Nova 7 Wireless Gaming Headset",
            "headset-steelseries-arctis-7"))
        self.assertTrue(matches(
            "Logitech G733 Wireless Gaming Headset",
            "headset-logitech-g733"))
        self.assertFalse(matches(
            "Logitech G Pro X Superlight Gaming Mouse",
            "headset-logitech-g-pro-x"))

    def test_keyboard_semi_vs_mechanical(self):
        semi = "Redragon Semi-Mechanical Gaming Keyboard Full Size Wired"
        self.assertTrue(matches(semi, "keyboard-semi-wired-full"))
        self.assertFalse(matches(semi, "keyboard-mechanical-wired-full"))
        mech = "Keychron Mechanical Keyboard TKL Wireless"
        self.assertTrue(matches(mech, "keyboard-mechanical-wireless-tkl"))
        self.assertFalse(matches(mech, "keyboard-semi-wired-full"))
        membrane = "Logitech Non-Mechanical Membrane Keyboard Wired Full Size"
        self.assertTrue(matches(membrane, "keyboard-membrane-wired-full"))
        self.assertFalse(matches(membrane, "keyboard-mechanical-wired-full"))

    def test_chairs(self):
        self.assertTrue(matches("Thunder Gaming Chair RGB", "chair-gaming"))
        self.assertFalse(matches("Thunder Gaming Chair RGB", "chair-office"))
        self.assertTrue(matches(
            "Ergonomic Mesh Office Chair", "chair-ergonomic-mesh"))
        self.assertFalse(matches(
            "Ergonomic Mesh Office Chair", "chair-office"))
        self.assertTrue(matches("Plain Office Chair Black", "chair-office"))


class TestCatalogWideUniqueness(unittest.TestCase):
    def test_representative_titles_match_exactly_one(self):
        cases = {
            "Sapphire Nitro RX 580 8GB GDDR5": "rx-580-8gb",
            "Corsair Vengeance 16GB DDR4 3200MHz Desktop RAM":
                "ram-ddr4-16gb-3200",
            "MSI 27 Inch 1440p 144Hz Gaming Monitor IPS":
                "monitor-27in-1440p-144hz",
            "Seasonic Focus 650W 80 Plus Gold PSU": "psu-650w-gold",
            "Thunder Micro ATX Gaming Case RGB": "case-matx-gaming",
            "Logitech G502 Hero Gaming Mouse": "mouse-logitech-g502-hero",
        }
        for title, part_id in cases.items():
            results = [r.part_id for r in match_against_catalog(title)]
            self.assertEqual(results, [part_id], title)


if __name__ == "__main__":
    unittest.main()
