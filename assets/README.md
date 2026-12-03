# Brand assets

| File | Use |
|---|---|
| `logo-dark.svg`, `logo-light.svg` | Wordmark with mark, transparent background, for light and dark pages. The top of the README picks one. |
| `gap-light.svg`, `gap-dark.svg` | The gap against arm angle, drawn by `scripts/make_gap_plot.py` from the analytic oracle, for light and dark pages. |
| `icon.svg` | The mark on a rounded tile, for an avatar or favicon. |
| `social-preview.png` | 1280 x 640, the GitHub social preview (Settings, Social preview). |
| `devpost-thumbnail.png` | 1500 x 1000, a 3:2 thumbnail for the Devpost project card (JPG, PNG or GIF, 5 MB at most). |
| `media/NAME.gif`, `media/NAME.png` | A README animation and its poster frame, recorded from a real run by `scripts/readme-media/build.sh`. `docs/readme-media.md` lists the clips and the limits. |

The mark is a schematic of what the tool measures. The light disc is the pin and the grey disc is the obstacle. The teal line is the measured gap. The dashed orange ring is the obstacle at the position where the gap falls below the requirement. The discs are drawn larger than the fixture's; the gap ratio is real (nominal 2.0 mm, adverse 0.8 mm).

The wordmark is set in Inter Display (SIL Open Font License 1.1) and stored as outline paths, so every viewer draws it the same way.

## Regenerate

```sh
uv run --with fonttools python scripts/make_brand.py /tmp/brand
firefox --headless --screenshot assets/social-preview.png --window-size=1280,640 file:///tmp/brand/card-social.html
firefox --headless --screenshot assets/devpost-thumbnail.png --window-size=1500,1000 file:///tmp/brand/card-devpost.html
cp /tmp/brand/icon.svg /tmp/brand/logo-dark.svg /tmp/brand/logo-light.svg assets/
```

The generator reads Inter Display from `/usr/share/fonts/opentype/inter/`. Change `FONT` in `scripts/make_brand.py` for another path.

## Coverage maps

`coverage-<record>-light.svg` and `coverage-<record>-dark.svg` draw one recorded analyst run each: the angle-by-offset box, the region where the analytic oracle gap is below the 1.5 mm requirement, the measured poses numbered in request order, and the 21 baseline grid points.

```sh
.venv/bin/python scripts/make_coverage_plot.py
```

The command reads every sanitised record in `assets/recorded/analyst-*.json` and writes both themes for each record into `assets/`. The records hold the provider, model, date, measured rows and baseline grid of the four runs of 2026-12-02. `tests/test_coverage_plot.py` refuses a key or a credentialed URL in a record and fails when a committed SVG differs from a fresh render.
