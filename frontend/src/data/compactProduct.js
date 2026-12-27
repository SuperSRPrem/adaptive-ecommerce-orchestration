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

export function compactProduct(product) {
  const title = String(product.product_title || '');
  // Only shorten at an explicit specification separator; don't invent model names.
  const first = title.split(/\s*\|\s*|,\s*(?=\d+(?:\.\d+)?\s*(?:GB|TB)\b)/i)[0].trim();
  const headline = first.length >= 16 && first.split(/\s+/).length >= 3 ? first : title;
  const open = (headline.match(/\(/g) || []).length;
  const close = (headline.match(/\)/g) || []).length;
  const name = open > close ? headline + ')'.repeat(open - close) : headline;

  const specs = [];
  const ram = title.match(/\b(\d+)\s*GB\s*(?:DDR[345]\w*\s*)?RAM\b|\bRAM\s*[:=-]?\s*(\d+)\s*GB\b/i);
  if (ram) specs.push(`${ram[1] || ram[2]} GB RAM`);
  const storage = title.match(/\b(\d+(?:\.\d+)?)\s*(GB|TB)\s*(?:of\s+)?(?:SSD|HDD|storage|ROM|NVMe)\b|\b(?:SSD|HDD|storage|ROM)\s*[:=-]?\s*(\d+(?:\.\d+)?)\s*(GB|TB)\b/i);
  if (storage) specs.push(`${storage[1] || storage[3]} ${(storage[2] || storage[4]).toUpperCase()} storage`);
  const capacity = title.match(/\b(\d+(?:\.\d+)?)\s*(?:cu\.?\s*ft\.?|cubic\s+feet)\b/i);
  if (capacity) specs.push(`${capacity[1]} cu. ft.`);
  const colour = simpleProductColour(product.product_color);
  if (colour) specs.push(colour);
  return { name, specs };
}
