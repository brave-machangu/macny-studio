# Approved creative assets

Only files you **own or are licensed to use** belong here. Nothing is ever downloaded from the
internet. A file is usable only after it is listed in `catalog.json`, and each entry is checked
at render time (`backend/app/assets_catalog.py`):
- The path stays inside `assets/` (no `..`, no symlink escape).
- The file exists and is PNG or JPEG.
- The SHA-256 matches.
- A licence and a source are recorded.

## Current assets (schema v2, see docs/PHASE_3B_VISUAL_PLAN.md §3)
| id | file | use |
|---|---|---|
| `macny-fashion-logo-light` | `brands/macny-fashion/logo/logo-light.png` | NOVA closing scene, dark backgrounds only |
| `macny-summer-dress-hero-01` | `products/macny-fashion/summer-dresses/hero-01.jpg` | NOVA opening; LUMEN view |
| `macny-summer-dress-flatlay-01` | `products/macny-fashion/summer-dresses/flatlay-01.jpg` | LUMEN view (contain-fit only) |
| `macny-summer-dress-detail-01` | `products/macny-fashion/summer-dresses/detail-01.jpg` | LUMEN view |

All four are **AI-generated** synthetic visuals of a fictional product (`source.method:
ai_generated`); no real person, third-party photo, external logo or price tag. Rights metadata is
recorded in `catalog.json`. To add an asset: put the file under `assets/`, add a v2 entry with
its `sha256sum`, real pixel size, licence and source; the validator refuses anything else.

Do not add photographs of real people without consent, and do not add copyrighted music.
