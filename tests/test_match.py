import unittest

import _bootstrap  # noqa: F401
from price_agent.catalog import get_part
from price_agent.match import match_against_catalog, match_title


def matches(title: str, part_id: str) -> bool:
    return match_title(title, get_part(part_id)).matched


class TestGpuVariants(unittest.TestCase):
    def test_1050_is_not_1050_ti(self):
        self.assertTrue(matches("MSI GeForce GTX 1050 2GB GDDR5", "gtx-1050-2gb"))
        self.assertFalse(matches("MSI GeForce GTX 1050 Ti 4GB", "gtx-1050-2gb"))
        self.assertTrue(matches("MSI GeForce GTX 1050 Ti 4GB", "gtx-1050-ti-4gb"))
        self.assertFalse(matches("GTX 1050 2GB", "gtx-1050-ti-4gb"))

    def test_rx580_vram_must_match_exactly(self):
        self.assertTrue(matches("Sapphire Pulse RX 580 8GB GDDR5", "rx-580-8gb"))
        self.assertFalse(matches("Sapphire Pulse RX 580 8GB", "rx-580-4gb"))
        self.assertTrue(matches("XFX RX580 4 GB", "rx-580-4gb"))
        self.assertFalse(matches("XFX RX 580 4GB", "rx-580-8gb"))

    def test_rx570_and_580_do_not_cross_match(self):
        self.assertTrue(matches("PowerColor RX 570 4GB", "rx-570-4gb"))
        self.assertFalse(matches("PowerColor RX 570 4GB", "rx-580-4gb"))
        self.assertFalse(matches("RX 5700 XT 8GB", "rx-570-8gb"))
        self.assertFalse(matches("RX 590 8GB", "rx-580-8gb"))

    def test_5060_ti_8_vs_16_and_non_ti(self):
        self.assertTrue(matches("MSI RTX 5060 Ti 16GB Ventus", "rtx-5060-ti-16gb"))
        self.assertFalse(matches("MSI RTX 5060 Ti 16GB Ventus", "rtx-5060-ti-8gb"))
        self.assertTrue(matches("Gigabyte RTX 5060 Ti 8GB", "rtx-5060-ti-8gb"))
        self.assertFalse(matches("Gigabyte RTX 5060 8GB", "rtx-5060-ti-8gb"))
        self.assertFalse(matches("RTX 5060 Ti Laptop GPU 8GB", "rtx-5060-ti-8gb"))

    def test_gpu_without_vram_is_ambiguous_not_matched(self):
        result = match_title("Sapphire RX 580 Graphics Card", get_part("rx-580-8gb"))
        self.assertFalse(result.matched)
        self.assertIn("ambiguous", result.reason)

    def test_not_a_component_listings_rejected(self):
        self.assertFalse(matches("RX 580 8GB Empty Box Only", "rx-580-8gb"))
        self.assertFalse(matches("GTX 1050 Ti 4GB Faulty For Parts", "gtx-1050-ti-4gb"))


class TestCpuVariants(unittest.TestCase):
    def test_ryzen_2600_vs_2600x(self):
        self.assertTrue(matches("AMD Ryzen 5 2600 Processor", "ryzen-5-2600"))
        self.assertFalse(matches("AMD Ryzen 5 2600X Processor", "ryzen-5-2600"))
        self.assertTrue(matches("AMD Ryzen 5 2600X Processor", "ryzen-5-2600x"))
        self.assertFalse(matches("AMD Ryzen 5 2600G APU", "ryzen-5-2600"))

    def test_i5_4th_gen_exact_model(self):
        self.assertTrue(matches("Intel Core i5 4570 3.2GHz", "i5-4570"))
        self.assertTrue(matches("Intel Core i5-4690 Processor", "i5-4690"))
        self.assertFalse(matches("Intel Core i5 4590", "i5-4570"))
        self.assertFalse(matches("Intel Core i5-4690K Unlocked", "i5-4690"))


class TestMotherboard(unittest.TestCase):
    def test_h81_and_h81m_same_family(self):
        self.assertTrue(matches("Gigabyte GA-H81M-S2PV Motherboard", "h81-motherboard"))
        self.assertTrue(matches("Asus H81M-K LGA1150", "h81-motherboard"))
        self.assertTrue(matches("MSI H81-P33", "h81-motherboard"))

    def test_other_chipsets_rejected(self):
        self.assertFalse(matches("Gigabyte B85M-D3H Motherboard", "h81-motherboard"))
        self.assertFalse(matches("Asus Z97-A Motherboard", "h81-motherboard"))
        self.assertFalse(matches("MSI H97 PC Mate", "h81-motherboard"))


class TestCatalogMatch(unittest.TestCase):
    def test_title_matches_exactly_one_part(self):
        results = match_against_catalog("Sapphire Nitro RX 580 8GB GDDR5")
        self.assertEqual([r.part_id for r in results], ["rx-580-8gb"])


if __name__ == "__main__":
    unittest.main()
