# Approved creative assets

Only files you **own or are licensed to use** belong here. Nothing is ever downloaded from the
internet. A file is usable only after it is listed in `catalog.json`, and each entry is checked
at render time (`backend/app/assets_catalog.py`):
- The path stays inside `assets/` (no `..`, no symlink escape).
- The file exists and is PNG or JPEG.
- The SHA-256 matches.
- A licence and a source are recorded.

## Enabling LUMEN's product-photo template for the demo
LUMEN currently renders its **typography product card** (`lumen_type_card`), an explicitly
labelled fallback, because no approved product image exists. To enable `lumen_gallery`:
1. Put an image you are licensed to use at `assets/products/macny-fashion/summer-dress.png`
   (portrait, ≥ 1080 px tall recommended).
2. Add this entry to `catalog.json` (fill in the real values):
```json
{ "id": "macny-summer-dress-1", "kind": "product_image",
  "path": "products/macny-fashion/summer-dress.png",
  "business": "Macny Fashion", "product": "Summer dresses",
  "license": "<your licence, e.g. 'owned by the business, used with permission'>",
  "source": "<who created it>", "sha256": "<sha256sum of the file>",
  "width": 1080, "height": 1350 }
```
`sha256sum assets/products/macny-fashion/summer-dress.png` prints the digest. Business and
product must match the campaign facts exactly (case-insensitive).

Do not add photographs of real people without consent, and do not add copyrighted music.
