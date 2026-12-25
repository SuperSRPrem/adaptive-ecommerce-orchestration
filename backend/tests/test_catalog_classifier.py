import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from catalog_classifier import classify_product


class ClassifierTests(unittest.TestCase):
    def test_accessories_from_prem_audit(self):
        titles = [
            "Camping without BEER -die cut vinyl decal for windows, cars, laptops, MacBook",
            "Purgo Mini USB C Hub Adapter Dongle for MacBook Air M1",
            "OMOTON Wireless Keyboard and Mouse Combo for Laptop with Windows",
            "45W AC Power Laptop Adapter Supply Charger Cord for HP Chromebook",
            "Bluetooth Headset Wireless Earpiece for Cell Phone Compatible with iPhone Android",
            "DEPSTECH Ear Wax Removal Tool Wireless Otoscope for iPhone Android Smart Phones",
            "Wireless Earbuds Charging Case Compatible with iPhone Android Smartphone",
            "Wireless Digital Microscope Compatible for iPhone Android",
            "SureCall Fusion4Home Cell Phone Signal Booster 5G/4G LTE",
            "Vtopmart Refrigerator Organizer Bins Clear Plastic Fridge Organizer",
            "BINCOO Fridge Door Water Pitcher 1.8 Liter",
            "Reusable storage bags freezer bags refrigerator",
            "Sorbus Soda Can Organizer Stackable Dispenser for Refrigerator",
            "Kitchen Spaces Compact Deli Bins Stackable Food Storage Organizer for Fridge",
            "Refrigerator Thermometer Wireless Digital Freezer Thermometer",
            "AEVETE Waterproof Digital Refrigerator Thermometer",
            "U191U Band Compatible with Apple Watch Stainless Steel Wristband",
            "Nenis Cartoon Soft Silicone Protective Frame Cover Case Compatible with Apple Watch",
        ]
        for title in titles:
            with self.subTest(title=title):
                self.assertIsNone(classify_product(title))

    def test_actual_devices_from_prem_audit(self):
        examples = {
            "laptop": [
                "Dell XPS 13 9370 Laptop Core i7 256GB SSD 8GB RAM Backlit Keyboard Windows",
                "Microsoft Surface Laptop 2 Intel Core i5 8GB RAM 256GB",
                "Acer Aspire 3 Premium Laptop AMD Radeon 4GB RAM 128GB SSD",
                "Apple MacBook Air 13.3-inch Laptop Intel Core i5 4GB RAM",
                "GPD MicroPC 6 inch Handheld Industry Laptop Windows 10 Pro 8GB RAM",
                "One Netbook Yoga 11th Core I7 Mini Pocket Laptop 16GB RAM",
            ],
            "phone": [
                "Apple iPhone XR 256GB Blue Locked",
                "Apple iPhone 6s Plus 128GB Rose Gold Renewed",
                "Apple Simple Mobile Prepaid Apple iPhone 11 Pro Max 64GB",
                "SAMSUNG Galaxy S21 Ultra 5G Fully Unlocked Android Smartphone",
                "GTStar Mini bluetooth handset phone Unlocked Mini Mobile Phone Single SIM",
            ],
            "refrigerator": [
                "Ivation 51 Bottle Compressor Wine Cooler Refrigerator Large",
                "Midea WHS-121LB1 Refrigerator 3.3 Cubic Feet Black",
                "Thor Kitchen French Door Refrigerator Ice Maker Stainless Steel",
            ],
            "watch": [
                "Armitron Sport Black Strap Orange Accented Digital Chronograph Watch",
                "Kronaby sekel Unisex Analog Quartz Watch with Leather Bracelet",
                "Michael Kors Womens Quartz Chronograph Stainless Steel Bracelet Watch",
                "Fossil Men's Collider Hybrid HR Smart Watch",
                "Orient Men's Japanese Automatic Stainless Steel Dress Watch",
                "Swatch Women's Quartz Silicone Strap Casual Watch",
                "Kids Smart Watch for Boys Girls Phone Game Smartwatch",
                "Ticwatch Pro Premium Smartwatch NFC Payment and GPS Compatible with iOS and Android",
            ],
        }
        for category, titles in examples.items():
            for title in titles:
                with self.subTest(title=title):
                    self.assertEqual(classify_product(title), category)


if __name__ == "__main__":
    unittest.main()
