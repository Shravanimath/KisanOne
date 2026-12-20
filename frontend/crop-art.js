/* KisanOne — Botanical Crop Illustration System
 * Palette: Forest Green #226F54 | Sage #87C38F | Cream #F4F0BB | Earth Brown #43291F | Crimson #DA2C38
 * Zero external image dependencies. Accurate crop-specific and category-level flat botanical art.
 */
(function (global) {
  "use strict";

  const PALETTE = {
    cereals:    { bg: "#F4F0BB", accent: "#E7DF95", fg: "#226F54", dark: "#43291F" },
    vegetables: { bg: "#EBF4EC", accent: "#D5E9D8", fg: "#226F54", dark: "#43291F" },
    fruits:     { bg: "#F7EFE8", accent: "#EFE0D1", fg: "#226F54", dark: "#43291F" },
    pulses:     { bg: "#F4F0CB", accent: "#E5DDA8", fg: "#226F54", dark: "#43291F" },
    oilseeds:   { bg: "#F6F2C4", accent: "#EAE29A", fg: "#226F54", dark: "#43291F" },
    spices:     { bg: "#F3EDE4", accent: "#E5D8C5", fg: "#226F54", dark: "#43291F" },
    commercial: { bg: "#EAF2EC", accent: "#D4E6D9", fg: "#226F54", dark: "#43291F" },
    flowers:    { bg: "#F7F1D8", accent: "#EDE1B2", fg: "#226F54", dark: "#43291F" },
    plantation: { bg: "#E6F1EA", accent: "#CCE2D4", fg: "#226F54", dark: "#43291F" },
    fodder:     { bg: "#EAF3E9", accent: "#D1E6CF", fg: "#226F54", dark: "#43291F" },
    other:      { bg: "#F1F3EE", accent: "#E0E6DA", fg: "#226F54", dark: "#43291F" },
  };

  // Artwork centered on a 64x64 coordinate canvas (scaled cleanly into both thumb & card plates).
  const CROP_GLYPHS = {
    wheat: `
      <path d="M32 54V14" stroke="#43291F" stroke-width="2.4" stroke-linecap="round"/>
      <ellipse cx="26" cy="18" rx="4.5" ry="7" transform="rotate(-28 26 18)" fill="#E4C85E" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="38" cy="18" rx="4.5" ry="7" transform="rotate(28 38 18)" fill="#E4C85E" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="25" cy="28" rx="4.8" ry="7.2" transform="rotate(-30 25 28)" fill="#F4F0BB" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="39" cy="28" rx="4.8" ry="7.2" transform="rotate(30 39 28)" fill="#F4F0BB" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="26" cy="39" rx="4.5" ry="6.8" transform="rotate(-32 26 39)" fill="#E4C85E" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="38" cy="39" rx="4.5" ry="6.8" transform="rotate(32 38 39)" fill="#E4C85E" stroke="#43291F" stroke-width="1.6"/>
      <path d="M32 10l-3 5M32 10l3 5" stroke="#43291F" stroke-width="1.5" stroke-linecap="round"/>
    `,
    potato: `
      <path d="M32 28c0-7-5-13-10-12 0 7 4 12 10 12Z" fill="#226F54" stroke="#43291F" stroke-width="1.6" stroke-linejoin="round"/>
      <path d="M32 28c0-7 6-14 12-12-1 8-5 12-12 12Z" fill="#87C38F" stroke="#43291F" stroke-width="1.6" stroke-linejoin="round"/>
      <path d="M12 36h40" stroke="#43291F" stroke-width="1.8" stroke-dasharray="3 3" stroke-linecap="round" opacity="0.45"/>
      <ellipse cx="26" cy="43" rx="11" ry="8" transform="rotate(-10 26 43)" fill="#D2A96F" stroke="#43291F" stroke-width="1.8"/>
      <ellipse cx="42" cy="45" rx="8.5" ry="6.5" transform="rotate(14 42 45)" fill="#C5965C" stroke="#43291F" stroke-width="1.8"/>
      <circle cx="22" cy="42" r="1.2" fill="#43291F"/><circle cx="29" cy="46" r="1.1" fill="#43291F"/><circle cx="43" cy="44" r="1.1" fill="#43291F"/>
    `,
    mustard: `
      <path d="M32 54V22" stroke="#226F54" stroke-width="2.4" stroke-linecap="round"/>
      <path d="M32 42c-7-1-11-5-11-10 6 0 11 4 11 10Z" fill="#87C38F" stroke="#43291F" stroke-width="1.5"/>
      <path d="M32 46c7-1 11-5 11-10-6 0-11 4-11 10Z" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <path d="M32 30L21 20M32 30L43 20" stroke="#226F54" stroke-width="2" stroke-linecap="round"/>
      <circle cx="32" cy="14" r="5" fill="#F0CF45" stroke="#43291F" stroke-width="1.4"/>
      <circle cx="21" cy="20" r="4.5" fill="#F4DC6B" stroke="#43291F" stroke-width="1.4"/>
      <circle cx="43" cy="20" r="4.5" fill="#F4DC6B" stroke="#43291F" stroke-width="1.4"/>
      <circle cx="32" cy="14" r="1.6" fill="#43291F"/><circle cx="21" cy="20" r="1.4" fill="#43291F"/><circle cx="43" cy="20" r="1.4" fill="#43291F"/>
    `,
    tomato: `
      <path d="M32 18V11" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <circle cx="32" cy="36" r="16" fill="#DA2C38" stroke="#43291F" stroke-width="2"/>
      <path d="M22 30c2-3 5-5 8-5" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" opacity="0.55"/>
      <path d="M32 20l-4-4-2 5-6 1 5 4 7-3 7 3 5-4-6-1-2-5-4 4Z" fill="#226F54" stroke="#43291F" stroke-width="1.5" stroke-linejoin="round"/>
    `,
    peas: `
      <path d="M16 42c6-16 20-26 32-24-4 17-16 28-32 24Z" fill="#87C38F" stroke="#43291F" stroke-width="2" stroke-linejoin="round"/>
      <circle cx="24" cy="36" r="4.6" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <circle cx="33" cy="30" r="4.6" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <circle cx="41" cy="24" r="4" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <circle cx="23" cy="34.5" r="1.1" fill="#F4F0BB" opacity="0.7"/>
      <circle cx="32" cy="28.5" r="1.1" fill="#F4F0BB" opacity="0.7"/>
      <path d="M48 18c3-4 6-5 6-2 0 4-4 6-6 2Z" fill="#226F54" stroke="#43291F" stroke-width="1.4"/>
    `,
    brinjal: `
      <path d="M32 14v-4" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M31 19c-7 2-12 10-12 19 0 9 6 15 13 15s13-6 13-15c0-9-5-17-14-19Z" fill="#5D3566" stroke="#43291F" stroke-width="2"/>
      <path d="M25 27c-2 4-2 8-1 12" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" opacity="0.35"/>
      <path d="M22 20c3-4 7-6 10-6s7 2 10 6l-5 2-5-3-5 3-5-2Z" fill="#226F54" stroke="#43291F" stroke-width="1.6" stroke-linejoin="round"/>
    `,
    chilli: `
      <path d="M24 17c-1-4 1-7 4-8" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M21 19c6-2 11 0 12 4 2 8 6 17 15 24-14 4-28-6-29-22 0-3 1-5 2-6Z" fill="#DA2C38" stroke="#43291F" stroke-width="2" stroke-linejoin="round"/>
      <path d="M19 20c4-4 11-4 15 1l-6 3-5-1-4-3Z" fill="#226F54" stroke="#43291F" stroke-width="1.6" stroke-linejoin="round"/>
      <path d="M25 28c1 6 5 12 10 15" stroke="#FFFFFF" stroke-width="1.9" stroke-linecap="round" opacity="0.45"/>
    `,
    onion: `
      <path d="M32 18c-2-5-2-9 0-11 2 2 2 6 0 11Z" fill="#87C38F" stroke="#43291F" stroke-width="1.5"/>
      <path d="M32 18c-9 5-15 14-15 22 0 8 7 13 15 13s15-5 15-13c0-8-6-17-15-22Z" fill="#C26D7E" stroke="#43291F" stroke-width="2"/>
      <path d="M32 19c-4 6-6 14-6 22 0 5 2 9 6 11M32 19c4 6 6 14 6 22 0 5-2 9-6 11" stroke="#43291F" stroke-width="1.2" opacity="0.4" fill="none"/>
    `,
    carrot: `
      <path d="M32 22c-3-6-8-10-12-9 2 6 6 9 12 9ZM32 22c3-6 8-10 12-9-2 6-6 9-12 9ZM32 22c0-7 1-11 0-14" stroke="#226F54" stroke-width="2.2" fill="#87C38F" stroke-linecap="round"/>
      <path d="M22 24h20L32 54 22 24Z" fill="#D97236" stroke="#43291F" stroke-width="2" stroke-linejoin="round"/>
      <path d="M26 32h7M28 40h6" stroke="#43291F" stroke-width="1.4" stroke-linecap="round" opacity="0.45"/>
    `,
    mango: `
      <path d="M34 15c2-4 5-6 8-5" stroke="#43291F" stroke-width="2" stroke-linecap="round"/>
      <path d="M36 16c5-4 12-3 12 2-4 4-9 4-12-2Z" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <path d="M31 18c-10 1-17 10-16 21 1 9 8 14 16 14 10 0 18-9 17-20-1-9-7-16-17-15Z" fill="#E8B93D" stroke="#43291F" stroke-width="2"/>
      <path d="M23 29c-1 5 0 10 3 13" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" opacity="0.45"/>
    `,
    apple: `
      <path d="M32 18c0-5 2-8 5-9" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M33 17c5-4 10-3 11 1-4 4-8 3-11-1Z" fill="#87C38F" stroke="#43291F" stroke-width="1.5"/>
      <path d="M32 21c-5-4-16-2-17 11-1 11 7 21 14 21 2 0 3-1 3-1s1 1 3 1c7 0 15-10 14-21-1-13-12-15-17-11Z" fill="#DA2C38" stroke="#43291F" stroke-width="2"/>
      <path d="M23 28c-2 4-2 8-1 12" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" opacity="0.45"/>
    `,
    paddy: `
      <path d="M26 54c0-18-6-28-10-34M38 54c0-18 6-28 10-34M32 54V16" stroke="#226F54" stroke-width="2.2" stroke-linecap="round" fill="none"/>
      <path d="M32 16c6 2 10 8 11 16M32 16c-6 2-10 8-11 16" stroke="#43291F" stroke-width="1.5" fill="none"/>
      <ellipse cx="43" cy="30" rx="3" ry="5" fill="#E4C85E" stroke="#43291F" stroke-width="1.3"/>
      <ellipse cx="21" cy="30" rx="3" ry="5" fill="#E4C85E" stroke="#43291F" stroke-width="1.3"/>
      <ellipse cx="32" cy="18" rx="3" ry="5" fill="#F4F0BB" stroke="#43291F" stroke-width="1.3"/>
    `,
    chickpea: `
      <path d="M32 52V18" stroke="#226F54" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M32 34c-8-1-12-5-12-10 6 0 12 4 12 10ZM32 38c8-1 12-5 12-10-6 0-12 4-12 10Z" fill="#87C38F" stroke="#43291F" stroke-width="1.5"/>
      <ellipse cx="22" cy="40" rx="6" ry="4.5" transform="rotate(-25 22 40)" fill="#C9A86A" stroke="#43291F" stroke-width="1.6"/>
      <ellipse cx="42" cy="42" rx="6" ry="4.5" transform="rotate(25 42 42)" fill="#D9B97C" stroke="#43291F" stroke-width="1.6"/>
    `,
    marigold: `
      <path d="M32 54V32" stroke="#226F54" stroke-width="2.4" stroke-linecap="round"/>
      <circle cx="32" cy="24" r="12" fill="#E89E31" stroke="#43291F" stroke-width="1.8"/>
      <circle cx="32" cy="24" r="8" fill="#F2C14E" stroke="#43291F" stroke-width="1.4"/>
      <circle cx="32" cy="24" r="3.5" fill="#43291F"/>
      <path d="M32 45c-7 0-11-4-11-8 6 0 11 3 11 8ZM32 48c7 0 11-4 11-8-6 0-11 3-11 8Z" fill="#87C38F" stroke="#43291F" stroke-width="1.5"/>
    `,
  };

  // Fallback category-level botanical illustrations covering ALL 11 categories.
  const CATEGORY_GLYPHS = {
    cereals: CROP_GLYPHS.wheat,
    vegetables: `
      <path d="M32 52V24" stroke="#226F54" stroke-width="2.4" stroke-linecap="round"/>
      <path d="M32 38c-11-1-16-8-15-16 8 0 15 6 15 16Z" fill="#87C38F" stroke="#43291F" stroke-width="1.8" stroke-linejoin="round"/>
      <path d="M32 32c10-2 15-8 15-16-8 0-15 6-15 16Z" fill="#226F54" stroke="#43291F" stroke-width="1.8" stroke-linejoin="round"/>
      <path d="M22 46h20" stroke="#43291F" stroke-width="1.8" stroke-linecap="round" opacity="0.45"/>
    `,
    fruits: `
      <path d="M32 20c0-5 2-8 5-9" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M33 19c5-4 10-3 11 1-4 4-8 3-11-1Z" fill="#226F54" stroke="#43291F" stroke-width="1.5"/>
      <circle cx="32" cy="36" r="15" fill="#87C38F" stroke="#43291F" stroke-width="2"/>
      <path d="M23 30c2-3 5-5 8-5" stroke="#FFFFFF" stroke-width="2.2" stroke-linecap="round" opacity="0.5"/>
    `,
    pulses: CROP_GLYPHS.chickpea,
    oilseeds: CROP_GLYPHS.mustard,
    spices: `
      <path d="M32 52V20" stroke="#43291F" stroke-width="2.2" stroke-linecap="round"/>
      <path d="M32 30c-9 0-14-6-13-13 8 0 13 5 13 13Z" fill="#226F54" stroke="#43291F" stroke-width="1.6"/>
      <path d="M32 36c9 0 14-6 13-13-8 0-13 5-13 13Z" fill="#87C38F" stroke="#43291F" stroke-width="1.6"/>
      <circle cx="24" cy="44" r="3.5" fill="#B57B44" stroke="#43291F" stroke-width="1.4"/>
      <circle cx="39" cy="46" r="3.2" fill="#8B5A2B" stroke="#43291F" stroke-width="1.4"/>
    `,
    commercial: `
      <path d="M24 54V16M32 54V12M40 54V20" stroke="#226F54" stroke-width="3.2" stroke-linecap="round"/>
      <path d="M21 30h6M29 26h6M29 38h6M37 34h6" stroke="#43291F" stroke-width="1.6" stroke-linecap="round"/>
    `,
    flowers: CROP_GLYPHS.marigold,
    plantation: `
      <path d="M32 54V28" stroke="#43291F" stroke-width="3" stroke-linecap="round"/>
      <path d="M32 28c-8-9-16-9-20-2 8-1 14 1 20 2ZM32 28c8-9 16-9 20-2-8-1-14 1-20 2ZM32 28c-6-12-2-18 0-20 2 2 6 8 0 20Z" fill="#226F54" stroke="#43291F" stroke-width="1.6" stroke-linejoin="round"/>
    `,
    fodder: `
      <path d="M32 54V20M22 54c0-16-4-24-8-28M42 54c0-16 4-24 8-28" stroke="#226F54" stroke-width="2.6" stroke-linecap="round" fill="none"/>
      <path d="M26 54c0-14 2-26 6-34M38 54c0-14-2-26-6-34" stroke="#87C38F" stroke-width="2.2" stroke-linecap="round" fill="none"/>
    `,
    other: `
      <path d="M32 52V24" stroke="#43291F" stroke-width="2.4" stroke-linecap="round"/>
      <path d="M32 34c-8-2-13-8-12-16 7 1 12 7 12 16Z" fill="#87C38F" stroke="#43291F" stroke-width="1.8" stroke-linejoin="round"/>
      <path d="M32 30c8-2 13-8 12-16-7 1-12 7-12 16Z" fill="#226F54" stroke="#43291F" stroke-width="1.8" stroke-linejoin="round"/>
    `,
  };

  function resolve(cropId, category) {
    const id = String(cropId || "").toLowerCase();
    const cat = String(category || "").toLowerCase();
    const pal = PALETTE[cat] || PALETTE.other;
    const glyph = CROP_GLYPHS[id] || CATEGORY_GLYPHS[cat] || CATEGORY_GLYPHS.other;
    return { pal, glyph };
  }

  function thumbSvg(cropId, category, label) {
    const { pal, glyph } = resolve(cropId, category);
    const safeLbl = String(label || cropId || "Crop").replace(/[<>&"]/g, "");
    return `<svg class="cat-crop-thumb" viewBox="0 0 64 64" role="img" aria-label="${safeLbl}" style="background:${pal.bg};">
      <circle cx="32" cy="32" r="26" fill="${pal.accent}" opacity="0.65"/>
      ${glyph}
    </svg>`;
  }

  function cardSvg(cropId, category, label) {
    const { pal, glyph } = resolve(cropId, category);
    const safeLbl = String(label || cropId || "Crop").replace(/[<>&"]/g, "");
    return `<svg class="crop-art-banner" viewBox="0 0 320 180" preserveAspectRatio="xMidYMid slice" role="img" aria-label="${safeLbl}" style="background:${pal.bg};width:100%;height:100%;display:block;">
      <rect width="320" height="180" fill="${pal.bg}"/>
      <ellipse cx="160" cy="176" rx="185" ry="42" fill="${pal.accent}"/>
      <circle cx="160" cy="86" r="64" fill="#FFFFFF" opacity="0.58"/>
      <circle cx="160" cy="86" r="64" fill="none" stroke="${pal.fg}" stroke-width="1.5" opacity="0.18"/>
      <g transform="translate(104, 28) scale(1.75)">${glyph}</g>
    </svg>`;
  }

  global.KisanCropArt = { thumbSvg, cardSvg, PALETTE };
})(window);
