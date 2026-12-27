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

export function compactProduct(product) {
  const title = String(product.product_title || '');
  // Only shorten at an explicit specification separator; don't invent model names.
  const first = title.split(/\s*\|\s*|,\s*(?=\d+(?:\.\d+)?\s*(?:GB|TB)\b)/i)[0].trim();
  const headline = first.length >= 16 && first.split(/\s+/).length >= 3 ? first : title;
  const open = (headline.match(/\(/g) || []).length;
  const close = (headline.match(/\)/g) || []).length;
  let name = withoutTechnicalModels(open > close ? headline + ')'.repeat(open - close) : headline);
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
  const storage = title.match(/\b(\d+(?:\.\d+)?)\s*(GB|TB)\s*(?:of\s+)?(?:SSD|HDD|storage|ROM|NVMe)\b|\b(?:SSD|HDD|storage|ROM)\s*[:=-]?\s*(\d+(?:\.\d+)?)\s*(GB|TB)\b/i);
  if (storage) specs.push(`${storage[1] || storage[3]} ${(storage[2] || storage[4]).toUpperCase()} storage`);
  const capacity = title.match(/\b(\d+(?:\.\d+)?)\s*(?:cu\.?\s*ft\.?|cubic\s+feet)\b/i);
  if (capacity) specs.push(`${capacity[1]} cu. ft.`);
  // Some listings have a blank colour field but explicitly end with a colour.
  const titleColour = title.match(/[,–]\s*(black|white|silver|grey|gray|blue|red|green|gold|pink|purple|brown|orange|yellow|beige|cream)\s*$/i);
  const colour = simpleProductColour(product.product_color || titleColour?.[1]);
  if (colour) specs.push(colour);
  return { name, specs };
}
