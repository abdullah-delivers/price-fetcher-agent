import unittest

import _bootstrap  # noqa: F401
from price_agent.pricing import Offer, band_for, verdict


def offers(prices, condition="used"):
    return [Offer(f"Store {i}", p, condition) for i, p in enumerate(prices)]


class TestBands(unittest.TestCase):
    def test_band_boundaries(self):
        median = 100_000
        self.assertEqual(band_for(92_000, median), "Excellent")   # 0.92
        self.assertEqual(band_for(95_000, median), "Good")        # 0.95
        self.assertEqual(band_for(100_000, median), "Fair")       # 1.00
        self.assertEqual(band_for(105_000, median), "High")       # 1.05
        self.assertEqual(band_for(120_000, median), "Overpriced") # 1.20


class TestVerdict(unittest.TestCase):
    def test_median_and_lowest(self):
        result = verdict("rx-580-8gb", offers([24_500, 26_000, 25_000, 31_000]), "used")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.median_pkr, 25_500)
        self.assertEqual(result.lowest_pkr, 24_500)
        self.assertEqual(result.n_stores, 4)

    def test_outliers_rejected_and_flagged(self):
        # 12,000 is < 0.7 x median; 60,000 is > 1.4 x median.
        result = verdict(
            "rx-580-8gb",
            offers([12_000, 24_500, 25_000, 26_000, 60_000]),
            "used",
        )
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.median_pkr, 25_000)
        self.assertEqual(
            sorted(o.price_pkr for o in result.rejected_outliers), [12_000, 60_000]
        )

    def test_insufficient_data_below_three_stores(self):
        result = verdict("rx-580-8gb", offers([25_000, 26_000]), "used")
        self.assertEqual(result.status, "insufficient_data")
        self.assertIsNone(result.median_pkr)

    def test_conditions_never_mixed(self):
        mixed = offers([25_000, 26_000], "used") + offers([48_000, 49_000, 50_000], "refurbished")
        used = verdict("rx-580-8gb", mixed, "used")
        self.assertEqual(used.status, "insufficient_data")  # only 2 used stores
        refurb = verdict("rx-580-8gb", mixed, "refurbished")
        self.assertEqual(refurb.status, "ok")
        self.assertEqual(refurb.median_pkr, 49_000)

    def test_one_offer_per_store_and_stock_filter(self):
        data = [
            Offer("Store A", 30_000, "used"),
            Offer("Store A", 25_000, "used"),          # same store, lower wins
            Offer("Store B", 26_000, "used"),
            Offer("Store C", 24_000, "used", in_stock=False),  # ignored
            Offer("Store D", 25_500, "used"),
        ]
        result = verdict("rx-580-8gb", data, "used")
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.n_stores, 3)
        self.assertEqual(result.lowest_pkr, 25_000)

    def test_invalid_condition_rejected(self):
        with self.assertRaises(ValueError):
            Offer("Store A", 25_000, "brand-new-ish")
        with self.assertRaises(ValueError):
            verdict("rx-580-8gb", offers([1, 2, 3]), "mint")


if __name__ == "__main__":
    unittest.main()
