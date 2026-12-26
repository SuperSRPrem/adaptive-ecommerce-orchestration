// Discrete options by category based on actual products.csv catalog
export const SPEC_OPTIONS = {
  laptop: {
    budget: { min: 20000, max: 150000, step: 5000, defaultMin: 40000, defaultMax: 80000 },
    ram: [
      { value: null, label: 'Any' },
      { value: 4, label: '4 GB+' },
      { value: 8, label: '8 GB+' },
      { value: 16, label: '16 GB+' },
      { value: 32, label: '32 GB+' },
      { value: 64, label: '64 GB+' },
    ],
    storage: [
      { value: null, label: 'Any' },
      { value: 128, label: '128 GB+' },
      { value: 256, label: '256 GB+' },
      { value: 512, label: '512 GB+' },
      { value: 1024, label: '1 TB+' },
      { value: 2048, label: '2 TB+' },
    ],
    screen: { min: 11.0, max: 18.0, step: 0.5, defaultMin: 15.0, defaultMax: 17.5 },
    brands: ['Any', 'HP', 'Apple', 'Lenovo', 'ASUS', 'Dell', 'Acer', 'Razer', 'Alienware', 'MSI'],
    colors: ['any', 'black', 'silver', 'gray', 'blue', 'red', 'white', 'gold'],
  },
  phone: {
    budget: { min: 8000, max: 100000, step: 2000, defaultMin: 20000, defaultMax: 60000 },
    ram: [
      { value: null, label: 'Any' },
      { value: 3, label: '3 GB+' },
      { value: 4, label: '4 GB+' },
      { value: 6, label: '6 GB+' },
      { value: 8, label: '8 GB+' },
      { value: 12, label: '12 GB+' },
    ],
    storage: [
      { value: null, label: 'Any' },
      { value: 32, label: '32 GB+' },
      { value: 64, label: '64 GB+' },
      { value: 128, label: '128 GB+' },
      { value: 256, label: '256 GB+' },
      { value: 512, label: '512 GB+' },
    ],
    screen: { min: 5.0, max: 7.0, step: 0.1, defaultMin: 5.5, defaultMax: 6.7 },
    brands: ['Any', 'Apple', 'Samsung Electronics', 'ASUS', 'OnePlus', 'Xiaomi', 'LG', 'NUU', 'BLU'],
    colors: ['any', 'black', 'silver', 'gray', 'blue', 'red', 'white', 'gold', 'rose gold', 'green'],
  },
  watch: {
    budget: { min: 2000, max: 60000, step: 1000, defaultMin: 5000, defaultMax: 35000 },
    features: [
      { value: null, label: 'Any Style / Use' },
      { value: 'heart rate', label: 'Fitness & Heart Rate' },
      { value: 'gps', label: 'Built-in GPS Tracking' },
      { value: 'waterproof', label: 'Waterproof / Swim' },
      { value: 'touchscreen', label: 'Touchscreen Smartwatch' },
    ],
    brands: ['Any', 'Samsung Electronics', 'Fossil', 'Garmin', 'Amazfit', 'TicWatch', 'GUESS', 'Diesel', 'iTouch'],
    colors: ['any', 'black', 'blue', 'pink', 'silver', 'rose gold', 'brown', 'green'],
  },
  refrigerator: {
    budget: { min: 10000, max: 120000, step: 5000, defaultMin: 25000, defaultMax: 80000 },
    capacity: [
      { value: null, label: 'Any Capacity' },
      { value: 1.7, label: 'Compact (up to 2.5 cu. ft.)' },
      { value: 3.0, label: 'Mid-Size (3.0–4.5 cu. ft.)' },
      { value: 5.0, label: 'Large (5.0+ cu. ft.)' },
    ],
    brands: ['Any', 'Danby', 'RCA', 'Cooluli', 'Midea', 'Galanz', 'BLACK+DECKER', 'Frigidaire', 'Kenmore'],
    colors: ['any', 'black', 'white', 'stainless steel', 'silver', 'red', 'gray'],
  },
};

export function getDefaults(category, saved = null) {
  const cfg = SPEC_OPTIONS[category];
  const defaults = {
    minPrice: cfg.budget.defaultMin,
    maxPrice: cfg.budget.defaultMax,
    ram: category === 'laptop' ? 16 : category === 'phone' ? 4 : null,
    storage: category === 'laptop' ? 512 : category === 'phone' ? 64 : null,
    minScreen: cfg.screen?.defaultMin ?? null,
    maxScreen: cfg.screen?.defaultMax ?? null,
    color: category === 'phone' ? 'any' : 'black',
    brand: 'Any',
    feature: category === 'watch' ? 'gps' : null,
    capacity: category === 'refrigerator' ? 3.0 : null,
  };
  if (!saved) return defaults;
  return {
    minPrice: saved.min_price ?? cfg.budget.min,
    maxPrice: saved.max_price ?? cfg.budget.max,
    ram: cfg.ram ? saved.min_ram_gb ?? saved.ram_gb ?? null : null,
    storage: cfg.storage ? saved.min_storage_gb ?? saved.storage_gb ?? null : null,
    minScreen: cfg.screen ? saved.min_screen_size ?? saved.screen_inches ?? cfg.screen.min : null,
    maxScreen: cfg.screen ? saved.max_screen_size ?? saved.screen_inches ?? cfg.screen.max : null,
    color: saved.color || 'any',
    brand: cfg.brands.find(b => b.toLowerCase() === String(saved.brand || "").toLowerCase()) || 'Any',
    feature: cfg.features ? saved.feature ?? null : null,
    capacity: cfg.capacity ? (saved.max_capacity_cu_ft === 2.5 ? 1.7 : saved.min_capacity_cu_ft ?? null) : null,
  };
}

export function buildTarget(category, { minPrice, maxPrice, ram, storage, minScreen, maxScreen, color, brand, capacity, feature }) {
  const categoryConfig = SPEC_OPTIONS[category];
  const target = { category };
  if (minPrice !== categoryConfig.budget.min || maxPrice !== categoryConfig.budget.max) {
    target.min_price = minPrice;
    target.max_price = maxPrice;
  }

  if (categoryConfig.ram && ram !== null) {
    target.min_ram_gb = ram;
  }
  if (categoryConfig.storage && storage !== null) {
    target.min_storage_gb = storage;
  }
  if (categoryConfig.screen && (minScreen !== categoryConfig.screen.min || maxScreen !== categoryConfig.screen.max)) {
    target.min_screen_size = minScreen;
    target.max_screen_size = maxScreen;
  }
  if (color && color !== 'any') {
    target.color = color;
  } else {
    target.color = null;
  }
  if (brand && brand !== 'Any') {
    target.brand = brand.toLowerCase();
    target.preferred_brand = brand;
  } else {
    target.brand = null;
  }
  if (categoryConfig.capacity && capacity !== null) {
    if (capacity === 1.7) target.max_capacity_cu_ft = 2.5;
    else {
      target.min_capacity_cu_ft = capacity;
      if (capacity === 3.0) target.max_capacity_cu_ft = 4.5;
    }
  }
  if (categoryConfig.features && feature !== null) {
    target.feature = feature;
  }

  return target;
}
