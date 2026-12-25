"""Conservative metadata-only classification for the expanded ESCI catalog."""
import re

def rx(pattern):
    return re.compile(pattern, re.I)

COMPATIBILITY = rx(r"\b(?:compatible\s+(?:with|for)|designed\s+for|works\s+with|fits|for)\b")
COMMON_ACCESSORY = rx(
    r"\b(?:case for|cover for|case compatible with|screen protector|tempered glass|"
    r"replacement battery|battery for|replacement screen|digitizer|replacement part|"
    r"inflatable|dummy phone|toy phone|display prop|party decoration)\b"
)
RULES = {
    "phone": (
        rx(r"\b(?:smart\s?phones?|cell\s?phones?|mobile phones?|iphone)\b"),
        rx(r"\b(?:android|unlocked|ios|ram|storage|mah|lte|4g|5g|sim|\d+\s?gb)\b"),
        rx(r"\b(?:phone case|iphone case|smartphone case|headsets?|headphones?|earbuds?|earphones?|"
           r"earpieces?|signal booster|microscope|otoscope|ear wax|selfie stick|charging station|"
           r"charging cable|wall charger|phone holder|phone mount|phone stand|phone grip|phone pouch|humidifier|memory card|card reader|dry bag|"
           r"sim card adapter|wireless charger|power bank|battery case|juice pack|charger cable|charging cord|lightning cable|projector|phone charger|smartphone charger|spy camera|security camera|telescope|controller|iphone app|android app|smartphone app|photo stick|photostick|flash drive|memory stick|tripod|smartphone mount|monitor stand|medical alert device|cell phone wallet|card holder|iphone holder|display adapter|dongle|stick on wallet|smartphone gimbal|handheld stabilizer)\b"),
    ),
    "laptop": (
        rx(r"\b(?:laptops?|notebook|macbook|chromebook)\b"),
        rx(r"\b(?:intel|amd|ryzen|ram|ssd|windows|nvidia|geforce|celeron|pentium|core i[3579]|"
           r"m[1234]|chrome\s?os)\b"),
        rx(r"\b(?:laptop bag|laptop sleeve|laptop case|laptop stand|lap desk|bed tray|"
           r"laptop charger|cooling pad|docking station|replacement keyboard|keyboard for|"
           r"decal|sticker|vinyl skin|usb[ -]?(?:c[ -]?)?(?:hub|adapter)|"
           r"dongle|power adapter|ac (?:power )?adapter|adapter supply|charger cord|"
           r"wireless keyboard|keyboard and mouse|keyboard mouse combo|laptop adapter|hard shell case|hardshell case|keyboard cover|chromebook tab|notebook upgrade kit|gaming mouse|computer mice|laptop cpu|laptop computer stand|laptop memory|memory module|sodimm[- ]?laptop|laptop ram|video game console|notebook installation kit)\b"),
    ),
    "watch": (
        rx(r"\b(?:smart\s?watch(?:es)?|apple watch|wristwatch|wrist watch|watch)\b"),
        rx(r"\b(?:smart\s?watch|apple watch|quartz|chronograph|analog|analogue|automatic|digital|gps|fitness tracker)\b"),
        rx(r"\b(?:watch band|watch strap|band for|strap for|replacement band|watch charger|"
           r"protective frame|protective cover|protective case|band compatible|strap compatible|"
           r"replacement strap|replacement wristband|case compatible|watch charging dock|toothbrush holder|watch straps|watch bands|motorcycle clock|motorbike digital clock|newbie to expert guide|guide with tips|users? guide|watch stand|watch winders?|watch box|watch storage)\b"),
    ),
    "refrigerator": (
        rx(r"\b(?:refrigerators?|fridges?)\b"),
        rx(r"\b(?:compact|mini|freezer|compressor|cubic feet|cubic foot|cu\.?\s?ft|"
           r"liters?|litres?|door|stainless steel|defrost)\b"),
        rx(r"\b(?:refrigerator filter|fridge filter|water filter|replacement shelf|door gasket|"
           r"refrigerator magnet|organizers?|organisers?|storage bins?|storage bags?|"
           r"storage containers?|freezer bags?|pitcher|carafe|thermometer|deli bins?|"
           r"food storage|can dispenser|ice cube tray|fridge mat|refrigerator mat|"
           r"egg holder|egg tray|door handle|door seal|make[ -]?up kit|fridge set|stainless steel cleaner|appliance cleaner|cleaner aerosol|door bin|conversion kit|mini fridge stand|fridge stand|washing machine pedestal|kitchen appliance package|handle covers?|replacement seal|fridge stickers?|refrigerator stickers?|wall mural|odor absorber|baking soda|kitchen package|propane grill|fridge magnets?|refrigerator magnets?|refrigerator door shelf|refrigerator fan|fridge fan|appliance bulb|light bulbs?|evaporator|fan motor|deodorizer|pretend play|playset|refrigerator door covers?|crisper container|airtight storage box)\b"),
    ),
}


def classify_product(title):
    if not isinstance(title, str) or not title.strip() or COMMON_ACCESSORY.search(title):
        return None
    primary = COMPATIBILITY.split(title, maxsplit=1)[0].strip()
    matches = [
        category for category, (device, hardware, exclude) in RULES.items()
        if device.search(primary) and hardware.search(title) and not exclude.search(title)
    ]
    return matches[0] if len(matches) == 1 else None
