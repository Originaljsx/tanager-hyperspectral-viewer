# Tanager in the Browser — streaming hyperspectral visualization from Zarr

**Live viewers (no install, no server — just open them):**

- **[Singrauli coalfield, India](https://originaljsx.github.io/tanager-hyperspectral-viewer/tanager-mining-gl.html)** — Tanager-1 ortho surface reflectance, 2025-03-05, over one of India's largest open-pit coal mining regions (EPSG:4326, ~30 m). Band-preset shortcuts jump to the visible bands, red edge, NIR, the SWIR windows, and the clay / carbonate absorption features at 2.16–2.34 µm.
- **[High-latitude scene, EPSG:3413](https://originaljsx.github.io/tanager-hyperspectral-viewer/tanager-leaflet-gl.html)** — the same instrument (strip `20250516_132954_74_4001`) rendered on a polar-stereographic Leaflet CRS with NASA GIBS basemaps, showing the pipeline is projection-agnostic.

Submitted to the [Planet Tanager Open Data Competition](https://www.planet.com/pulse/announcing-the-tanager-open-data-competition/).
Imagery © 2025 Planet Labs PBC, [Tanager Open Data Catalog](https://www.planet.com/data/stac/browser/open-data/tanager-core-imagery/catalog.json), CC BY 4.0. Code Apache 2.0.

## What this is

A single HTML file that turns a 426-band Tanager-1 scene into an interactive
instrument:

- **Any band, on demand.** A wavelength slider (376–2499 nm) refetches only
  that band's chunks; presets jump to diagnostic features (red edge, iron
  oxide, clay 2200 nm, carbonate 2340 nm).
- **Click for a full spectrum.** Clicking any pixel plots all 426 values from
  a spectral-major copy of the cube on its **native UTM grid** — one chunk per
  spectrum, never resampled, so the plotted numbers are the values Planet
  delivered. Up to three click markers are kept, colored to match their traces,
  and every plot offers the equivalent `xarray` snippet to reproduce it.
- **Draw a box, get a 3D image cube.** A drawn region is fetched for **every
  band at once** and volume-rendered in WebGL2 (`cube-gl/`) the way
  HyperCoast's `image_cube` renders in PyVista — max-intensity, composited
  volume with threshold and density controls, orthogonal slices, band
  clipping, a scrubbable spectral cut — except the data arrives as Zarr chunks
  and **nothing leaves the browser**. Oversized boxes keep their full drawn
  extent and stride-sample instead of shrinking.

There is no backend, no tile server, no build step. The page fetches Zarr v3
chunks over plain HTTPS byte ranges from a static bucket and renders them
through [`leaflet-zarr-gl`](https://github.com/Originaljsx/leaflet-zarr-gl)
(vendored here as `zarr-gl/`), a standalone WebGL2 Leaflet layer: one shared
canvas and GL context, per-tile textures, reprojection done per fragment in
the shader. Hosting a 426-band hyperspectral scene costs exactly what static
file hosting costs.

## Why the Zarr layout is the whole trick

Hyperspectral asks two opposite questions of the same cube, and one chunking
cannot serve both. The converted store therefore carries **two copies with
transposed chunk layouts**:

| question | group | chunks | cost of one answer |
| --- | --- | --- | --- |
| "show me band *i*" | `0/`, `1/`, `2/` (multiscale pyramid) | `(1, 256, 256)` | ~190 KB per map tile |
| "show me pixel *(x,y)*'s spectrum" | `spectra/` (native UTM grid) | `(426, 16, 16)` | ~280 KB for all 426 bands |

The render pyramid is reprojected for the map (2×/4× NaN-aware mean
overviews); the `spectra/` group stays on the delivered 30 m UTM grid and is
never resampled. The drawn-box image cube reads the same `spectra/` group —
a 96×96 box is a few dozen chunk reads rather than 426 band reads.

```
tanager_mining_4326.zarr/
  zarr.json                    multiscales -> "0","1","2"; variable, proj4, epsg,
                               wavelengths_nm, good_wavelengths, clim_hint, spectra_group
  0/surface_reflectance        (wavelength, y, x) float32, chunks (1, 256, 256), ~30 m
  0/{x,y,wavelength,good_wavelengths}
  1/… 2/…                      2x / 4x decimated (NaN-aware mean)
  spectra/surface_reflectance  (wavelength, y, x), chunks (426, 16, 16), native UTM
  spectra/{x,y,wavelength,good_wavelengths}
```

Both grids use float32 with `NaN` as the Zarr fill value, which the fragment
shader discards with a `raw != raw` test — no `_FillValue` plumbing anywhere.

## From Planet's delivery to this store

The scenes were downloaded from the Tanager Open Data Catalog as `ortho_sr`
HDF5 granules and converted to the layout above (HDF5 → Icechunk repository →
plain Zarr v3 export shaped for the viewer). The original conversion tooling
(`tanager_ic`) predates this repo; `tools/make_gl_store.py` is a clean,
documented **reference implementation** of the same pipeline: point it at a
`(band, y, x)` reflectance cube and it writes the dual-layout multiscale store
this viewer reads, attributes and all. `tools/README.md` walks through each
stage and the choices behind it.

## Running locally

```bash
python -m http.server 8000
# open http://localhost:8000/tanager-mining-gl.html
```

The pages try a store sitting next to themselves first
(`./tanager_mining_4326.zarr`, symlink is fine) and fall back to the public
CloudFront copies; `?store=<url>` overrides both, so the same page can be
pointed at any store with this layout.

## Repository map

| path | what |
| --- | --- |
| `tanager-mining-gl.html` | Singrauli viewer (EPSG:4326) — start here |
| `tanager-leaflet-gl.html` | polar-stereographic viewer (EPSG:3413) |
| `zarr-gl/` | vendored [`leaflet-zarr-gl`](https://github.com/Originaljsx/leaflet-zarr-gl): chunk fetch, cache, per-fragment reprojection |
| `cube-gl/` | WebGL2 volume renderer for the drawn-box image cube |
| `zarr-maps/` | colormap builder (built bundle) |
| `tools/` | reference conversion pipeline: HDF5 `ortho_sr` → dual-layout Zarr |

## Credits

- Imagery: © 2025 Planet Labs PBC, Tanager Open Data Catalog, CC BY 4.0.
  Scenes `20250305_053421_32_4001` (Singrauli) and `20250516_132954_74_4001`.
- Cube rendering concept: [HyperCoast](https://hypercoast.org)'s `image_cube`,
  reimagined for streaming chunks in the browser.
- Code: Apache 2.0, see [LICENSE](LICENSE).
