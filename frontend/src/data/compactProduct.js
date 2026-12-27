// Display-only helpers. Keep the original catalog title and colour unchanged.
export function simpleProductColour(value) {
  const raw = String(value || '').trim();
  const matches = Array.from(raw.toLowerCase().matchAll(/\b(?:black|white|silver|grey|gray|blue|red|green|gold|pink|purple|brown|orange|yellow|beige|cream)\b/g), match =>
    match[0] === 'gray' ? 'grey' : match[0]);
  const colours = [...new Set(matches)];
  if (colours.length) return colours.map(colour => colour[0].toUpperCase() + colour.slice(1)).join(' / ');
  if (/\bstainless steel\b/i.test(raw)) return 'Stainless steel';
  return raw;
}

// Long alphanumeric manufacturer identifiers, not familiar consumer names
// such as A51, S21, M1, L340, or x360. Exclude common hardware specifications.
export function technicalModelNumbers(title) {
  const tokens = String(title || '').match(/\b[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*\b/g) || [];
  return [...new Set(tokens.filter(token =>
    token.replace(/-/g, '').length >= 6 &&
    /[0-9]/.test(token) &&
    !/^(?:DDR|LPDDR|HDMI|USB|PCI|NVME|WIFI|FHD|QHD|UHD|RTX|GTX|GDDR|BLUETOOTH)/.test(token) &&
    !/^(?:[A-Z]*\d+(?:GB|TB|HZ|MHZ|GHZ|MAH|W|V|P|MM))$/.test(token)
  ))];
}

export function withoutTechnicalModels(title) {
  let name = String(title || '');
  for (const model of technicalModelNumbers(name)) {
    // Model tokens consist only of letters, numbers and hyphens.
    name = name.replace(new RegExp('\\b' + model + '\\b', 'g'), '');
  }
  return name.replace(/\(\s*\)/g, '').replace(/\s{2,}/g, ' ').replace(/\s+,/g, ',').trim();
}

// Prefer a recognizable product family/model, not a listing's advertising copy.
function compactName(title) {
  let name = withoutTechnicalModels(title)
    .replace(/\bSAMSUNG\b/g, 'Samsung')
    .replace(/\bAPPLE\b/g, 'Apple')
    .replace(/\bUSHINING\b/g, 'Ushining')
    .replace(/\b(?:factory\s+|fully\s+)?unlocked\b/gi, '')
    .replace(/\[(?:locked|unlocked)\]|\((?:renewed|refurbished|previous model)\)/gi, '')
    .replace(/\b(?:newest|latest|new)\s+(?=[A-Z])/gi, '')
    .replace(/\b\d+(?:\.\d+)?\s*(?:[- ]?inches?\b|['"”])\s*/gi, ' ')
    .replace(/\s{2,}/g, ' ').trim();
  const families = [
    /\b(?:Apple\s+)?iPhone\s+(?:\d{1,2}(?:s|c)?|XR|XS|X|SE)(?:\s+(?:Pro Max|Pro|Plus|Max|Mini|\d(?:st|nd|rd) Generation))?/i,
    /\b(?:Samsung\s+)?Galaxy\s+(?:(?:S|A|M|F)\d{1,3}(?:e|s)?|Note\s+\d+|Z\s+(?:Flip|Fold)\s*\d*|Watch\s*\d*)(?:\s+(?:Ultra|Plus|FE|Classic|Active|Pro))?(?:\+)?(?:\s+[A-Z]\d{3}[A-Z])?(?:\s+5G)?/i,
    /\b(?:ASUS\s+)?ROG\s+(?:Gaming\s+)?Phone\s+\d+(?:\s+(?:Pro|Ultimate))?/i,
    /\b(?:Apple\s+)?MacBook\s+(?:Air|Pro)(?:\s+M\d(?:\s+(?:Pro|Max))?)?/i,
    /\b(?:Lenovo\s+)?(?:ThinkPad|IdeaPad|ThinkBook|Legion|Yoga)\s+[A-Z]?\d{1,4}[a-z0-9]*(?:\s+(?:Yoga|Pro|Slim))?/i,
    /\b(?:Dell\s+)?(?:Latitude|Inspiron|XPS|Precision|Vostro)\s+[A-Z]?\d{1,4}[a-z0-9]*(?:\s+(?:Plus|Pro))?/i,
    /\b(?:HP\s+)?(?:ProBook|EliteBook|Pavilion|Envy|Spectre)\s+[A-Z]?\d{1,4}[a-z0-9]*(?:\s+(?:G\d|x360))?/i,
    /\b(?:Apple\s+)?Watch\s+(?:Series\s+\d+|SE|Ultra(?:\s+\d+)?)/i,
    /\b(?:Google\s+)?Pixel\s+\d+[a-z]?(?:\s+(?:Pro|XL))?/i,
    /\b(?:Ushining\s+)?(?:[2345]G\s+)?Flip\s+(?:Cell\s+)?Phone\b/i,
  ];
  for (const pattern of /\b(?:user guide|manual|for dummies)\b/i.test(title) ? [] : families) {
    const match = name.match(pattern);
    // Do not turn an arbitrary compatible-with title into a different product.
    if (match && match.index === 0) return match[0]
      .replace(/\s+[A-Z]\d{3}[A-Z](?=\s|$)/g, '')
      .replace(/\bFlip Cell Phone\b/i, 'Flip Phone');
  }
  name = name.replace(/^\s*[-–,]+\s*/, '');
  // Keep the leading identity; break at specification/feature boundaries.
  const head = name.split(/\s*\|\s*|\s*[,;:(\[]\s*|\s+[-–—]\s*(?=\d|[A-Z]{2,}\b)|[-–—](?=\d+\.\d+)|\s+(?=\d+(?:\.\d+)?\s*(?:GB|TB|GHz|MHz|mAh|mm|inch\b|inches\b|["”]))|\s+(?=\b(?:with|compatible with|for seniors|for kids|US version|international version|dual[- ]sim|single[- ]sim|Android smartphone|Android cell phone|GSM|CDMA|SOS|full HD|HD|FHD|UHD|Intel(?: Core)?|AMD Ryzen)\b)/i)[0]
    .replace(/[\s,\-–—]+$/, '').trim();
  const words = (head || name || title).replace(/\s+HD$/i, '').split(/\s+/);
  // Where the listing gives only a brand before specifications, retain its
  // actual device type when explicitly present, rather than a brand-only name.
  if (words.length === 1) {
    const kind = title.match(/\b(?:smartwatch|smart watch|flip phone|cell phone|smartphone|laptop|notebook|watch|phone)\b/i);
    if (kind && !name.toLowerCase().startsWith(kind[0].toLowerCase())) return words[0] + ' ' + kind[0];
  }
  return words.slice(0, 8).join(' ');
}

export function compactProduct(product) {
  const title = String(product.product_title || '');
  let name = compactName(title);
  // For refrigerators, show the catalog brand when it is actually in the title
  // and the product type; capacity/colour are displayed separately below.
  if (product.category === 'refrigerator' || /\b(?:fridge|refrigerator)\b/i.test(title)) {
    const brand = String(product.product_brand || '').trim();
    const brandInTitle = brand && title.toLowerCase().includes(brand.toLowerCase()) ? brand : '';
    const kind = /\b(?:mini|compact|small)\b/i.test(title) ? 'Mini Fridge' : 'Refrigerator';
    name = [brandInTitle, kind].filter(Boolean).join(' ');
  }
  if (!name) name = title;

  const specs = [];
  const ram = title.match(/\b(\d+)\s*GB\s*(?:DDR[345]\w*\s*)?RAM\b|\bRAM\s*[:=-]?\s*(\d+)\s*GB\b/i);
  if (ram) specs.push(`${ram[1] || ram[2]} GB RAM`);
  const storage = title.match(/\b(\d+(?:\.\d+)?)\s*(GB|TB)\s*(?:of\s+)?(?:PCIe\s+)?(?:SSD|HDD|storage|ROM|NVMe)\b|\b(?:SSD|HDD|storage|ROM)\s*[:=-]?\s*(\d+(?:\.\d+)?)\s*(GB|TB)\b/i);
  if (storage) specs.push(`${storage[1] || storage[3]} ${(storage[2] || storage[4]).toUpperCase()} storage`);
  else if (product.category === 'phone') {
    // A single standalone, plausible phone capacity is commonly the model's
    // storage variant. Do not infer storage from RAM or expandable card claims.
    const capacities = [...title.matchAll(/\b(\d+(?:\.\d+)?)\s*(GB|TB)\b/gi)]
      .filter(match => {
        const before = title.slice(Math.max(0, match.index - 45), match.index);
        const after = title.slice(match.index + match[0].length, match.index + match[0].length + 28);
        return (match[2].toUpperCase() === 'TB' || Number(match[1]) >= 32) &&
          !/\b(?:RAM|memory card|micro\s*SD|expandable|up to|supports?)\s*[:=-]?\s*$/i.test(before) &&
          !/^\s*(?:RAM|DDR\w*|micro\s*SD|SD card|memory card|expandable)\b/i.test(after);
      }).map(match => `${match[1]} ${match[2].toUpperCase()}`);
    const unique = [...new Set(capacities)];
    if (unique.length === 1) specs.push(`${unique[0]} storage`);
  }
  const capacity = title.match(/\b(\d+(?:\.\d+)?)\s*(?:cu\.?\s*ft\.?|cubic\s+feet)\b/i);
  if (capacity) specs.push(`${capacity[1]} cu. ft.`);
  // Some listings have a blank colour field but explicitly end with a colour.
  const titleColour = title.match(/[,–]\s*(black|white|silver|grey|gray|blue|red|green|gold|pink|purple|brown|orange|yellow|beige|cream)\s*$/i);
  const colour = simpleProductColour(product.product_color || titleColour?.[1]);
  if (colour) specs.push(colour);
  return { name, specs };
}
