# Phase 3B — Commercial visual quality

Status: **partly implemented (2026-12-27).** The team supplied 4 of the 13 planned assets
(the "minimum useful set": light logo, hero, detail, flat lay; all AI-generated, recorded as
`ai_generated`). Implemented with them (§0); the rest of this plan remains open.

## 0. Implemented
| Area | What changed | Evidence |
|---|---|---|
| Catalogue | schema v2 validator: kinds, roles, licence/source objects (method stated honestly), magic bytes, **real pixel size from the file header**, SHA-256, `contains_text`, people ⇒ model release, path escape; v1 entries still valid; WebP accepted | `tests/test_assets_v2.py` (7 invalid-entry cases) |
| Assets | `assets/brands/macny-fashion/logo/logo-light.png`, `assets/products/macny-fashion/summer-dresses/{hero,detail,flatlay}-01.jpg`, merged into `assets/catalog.json` by id (no conflicts; checksums verified) | catalogue load: 3 views + 1 logo, 0 issues |
| NOVA | opening scene = full-frame hero behind a smooth gradient scrim (10-step ramps; FFmpeg boxes are flat); hook block ends above the bottom 20 % safe zone; light logo on the closing scene **only** in `nova_evening` (no dark logo was supplied, so daylight omits it and says so) | live renders, both templates, SENTINEL PASS |
| LUMEN | `lumen_gallery` rotates hero / flat lay / bow detail as views of one product; flat lay contain-fit (`safe_crop: false`), never stretched | live render, SENTINEL PASS |
| Fix | the product card was drawn **over** the photo (images render below boxes), so `lumen_gallery` showed an empty card; latent since Phase 3 because no image existed; OCR cannot see it. New `Scene.underlay_boxes` puts the card under the photo | pixel-spread test on a real render |
| ORBIT | unchanged (type-led, as the asset README asks) | SENTINEL PASS |

Live regeneration (Ollama, default preset): NOVA `nova_evening` 9/9 facts (min OCR confidence
91.7) and `nova_daylight` 9/9 (91.7); LUMEN `lumen_gallery` 8/8 (92.2); ORBIT 8/8 (90.4); zero
contradictions; frames at every stable window and transition inspected visually.

**Still open:** NOVA photo reveal mask; LUMEN multi-product round-robin (one product supplied);
ORBIT phrase line-breaking and kinetic variety; logo-dark, cutout, lifestyle, backgrounds,
16:9 hero; contrast measured on actual pixels (today: palette-based check + SENTINEL OCR as the
empirical check); the shared safe-zone rule for *all* scenes (the existing brand header sits in
the top 12 %); the evening header over the photo is legible but faint.

## 1. Planned improvements

### NOVA (premium editorial)
- Full-screen product photography as the scene background (`ImageLayer` cover-fit + slow
  Ken-Burns pan, already supported by the IR), elegant editorial compositions.
- Readability via controlled gradients: a vertical scrim (`BoxLayer` gradient band) behind text;
  contrast is checked against the **actual pixels** under each text box, not the palette.
- Smooth product reveals (mask/slide reveal of the hero image over 0.6–0.8 s, finishing before
  the scene's stable window so OCR timing is unchanged).
- Stronger typography hierarchy (kicker / headline / price); keep the premium palette; reduce
  empty space by letting the photo fill the frame.

### LUMEN (product showcase)
- Use approved product images instead of the repeated "SUMMER DRESSES" type card (the card stays
  as the labelled fallback when no image is approved).
- Multiple products per campaign (one approved image per product scene, round-robin), product-
  specific layouts (hero, detail crop, flat-lay card), detail crops and reveals.
- The product stays visually dominant (≥ 45 % of frame area); no identical card repeated across
  scenes (layout chosen per beat).

### ORBIT (kinetic typography)
- Line breaking by phrase, not by word: balance lines by width, keep number+unit and short
  function words together ("30% OFF", "by Macny"), never more than 3 lines per text block.
- Intentional kinetic typography: per-beat motion direction (left/right/up), staggered word
  entrances, scale punches on the offer — all settling before the stable window.
- Varied compositions and fewer identical transitions (rotate xfade types per scene pair);
  keep the high contrast.

### Shared
- Approved local PNG, JPEG **and WebP** (WebP is not accepted yet; `assets_catalog.py` gains it).
- Brand logo placement (corner bug or end card), aspect ratio always preserved (cover or
  contain, never stretch), focal-point-aware safe cropping, mobile safe zones (top 12 %, bottom
  20 % kept free of critical facts for platform UI overlays).
- Facts stay readable and inside the stable OCR windows; locked-fact protections, cancellation
  and artifact integrity unchanged. The existing tests must keep passing, and the OCR smoke test
  must still read 8/8 facts per style with images behind the text.

## 2. Image assets needed (you supply; nothing is downloaded)

All files go under `assets/`. Commit only files you are licensed to redistribute; otherwise keep
them local (add their paths to `.gitignore`). Every file must be listed in `assets/catalog.json` with
its SHA-256 before any producer may use it.

**Content rules for every image** (important for verification):
- **No text, numbers, prices, percentages, dates, logos of other brands or watermarks inside
  the image.** SENTINEL reads every frame; a visible "50%" or "$20" tag in a photo is an
  unapproved claim and will (correctly) fail the video.
- Real products of the synthetic business only; no real people unless you hold a model release
  (then set `people_present: true` and `model_release: true`).
- sRGB, JPEG quality ≥ 90 or lossless PNG/WebP, ≤ 8 MB per file.

| # | File (relative to `assets/`) | Kind / role | Size (px) | Composition |
|---|---|---|---|---|
| 1 | `brands/macny-fashion/logo/logo-light.png` | logo | 1200 × 400, transparent | Light (cream/white) logo for dark scenes; ≥ 40 px padding; no tagline text |
| 2 | `brands/macny-fashion/logo/logo-dark.png` | logo | 1200 × 400, transparent | Dark version for light scenes |
| 3 | `products/macny-fashion/summer-dresses/hero-01.jpg` | product_image / hero | 1080 × 1920 (9:16) | One full-length dress, centred; dress within the middle 60 % of height; top 15 % and bottom 25 % plain/low-detail (text zones); soft even light |
| 4 | `products/macny-fashion/summer-dresses/hero-02.jpg` | product_image / hero | 1080 × 1920 | Second dress or colourway, same rules (multi-product) |
| 5 | `products/macny-fashion/summer-dresses/hero-03.jpg` | product_image / hero | 1080 × 1920 | Third dress, same rules |
| 6 | `products/macny-fashion/summer-dresses/detail-01.jpg` | product_image / detail | 1080 × 1080 | Fabric print / texture close-up filling the frame |
| 7 | `products/macny-fashion/summer-dresses/detail-02.jpg` | product_image / detail | 1080 × 1080 | Neckline, straps or stitching close-up |
| 8 | `products/macny-fashion/summer-dresses/flatlay-01.jpg` | product_image / flatlay | 1080 × 1350 (4:5) | Dress laid flat on a plain surface, ≥ 10 % margin all round (LUMEN cards) |
| 9 | `products/macny-fashion/summer-dresses/cutout-01.png` | product_image / cutout | 1200 × 1800, transparent | Dress isolated on transparent background, clean edges (reveals, composites) |
| 10 | `products/macny-fashion/summer-dresses/lifestyle-01.jpg` | product_image / lifestyle | 1080 × 1920 | Dress worn or on a mannequin/hanger in a simple setting; needs a model release if a person is shown |
| 11 | `brands/macny-fashion/backgrounds/texture-01.jpg` | background | 1080 × 1920 | Abstract fabric or paper texture in brand colours, low contrast, no product (ORBIT/typography scenes) |
| 12 | `brands/macny-fashion/backgrounds/evening-01.jpg` | background | 1080 × 1920 | Dark, softly lit backdrop (NOVA evening template) |
| 13 | `products/macny-fashion/summer-dresses/hero-wide-01.jpg` | product_image / hero | 1920 × 1080 (16:9) | Optional: landscape hero for 16:9 campaigns; product in the right or left third |

Minimum useful set: **1, 3, 6, 8** (logo, one hero, one detail, one flat-lay). Larger sources are
fine (they are downscaled); smaller than listed will be refused for full-screen use.

## 3. Catalogue schema (`assets/catalog.json`, version 2)

```json
{
  "version": 2,
  "assets": [
    {
      "id": "macny-summer-dress-hero-01",
      "kind": "product_image",
      "role": "hero",
      "path": "products/macny-fashion/summer-dresses/hero-01.jpg",
      "format": "jpeg",
      "width": 1080,
      "height": 1920,
      "sha256": "<sha256sum of the file>",
      "business": "Macny Fashion",
      "product": "Summer dresses",
      "variant": "Coral wrap dress",
      "focal_point": {"x": 0.5, "y": 0.48},
      "safe_crop": true,
      "contains_text": false,
      "people_present": false,
      "model_release": null,
      "license": {
        "type": "owned",
        "holder": "<who owns the rights>",
        "granted_to": "MACNY Studio hackathon demo",
        "scope": "promotional video rendering, demo and judging",
        "expires": null,
        "proof": "<where the permission is recorded>"
      },
      "source": {
        "creator": "<photographer / designer>",
        "created": "2026-12-28",
        "method": "photographed"
      }
    }
  ]
}
```

Field rules (validated in code before use, an invalid entry is skipped with a recorded issue):
- `kind`: `product_image` | `logo` | `background`; `role` for product images: `hero` | `detail`
  | `flatlay` | `cutout` | `lifestyle`.
- `business` (+ `product` for product images) must match the campaign facts (case-insensitive);
  logos and backgrounds are brand-level (`product` omitted).
- `path` stays inside `assets/`; file exists; extension and magic bytes are PNG/JPEG/WebP; SHA-256
  matches; real pixel size matches `width`/`height`.
- `focal_point` (0–1 normalised) drives safe cropping; `safe_crop: false` means contain-fit only.
- `contains_text` must be `false` for anything placed behind facts.
- **Licence metadata is mandatory**: `license.type` (`owned` | `licensed` | `commissioned` |
  `public_domain`), `holder`, `scope`; `source.creator`, `source.method` (`photographed` |
  `designed` | `ai_generated` — stated honestly; an AI-generated image is never described as a
  photograph). Missing licence or source → not usable.
- `people_present: true` requires `model_release: true`.

`sha256sum <file>` prints the digest. If a digest or size is wrong, the asset issue list says so
(sizes are read with ffprobe; no new image library is added).
