# Tanager Hyperspectral Viewer

Browser-based visualization of Planet Tanager-1 hyperspectral scenes, rendered
directly from the data with client-side WebGL. No server, no installation.

**Live viewers:**

- [Singrauli coalfield, India](https://originaljsx.github.io/tanager-hyperspectral-viewer/tanager-mining-gl.html)
  (2025-03-05, EPSG:4326 at the native ~30 m). Band presets for the red edge,
  iron oxide, and the clay and carbonate absorption features at 2160 to 2340 nm.
- [Strip 20250516_132954, EPSG:3413](https://originaljsx.github.io/tanager-hyperspectral-viewer/tanager-leaflet-gl.html)
  (2025-05-16). The same viewer on a polar-stereographic Leaflet CRS with NASA
  GIBS basemaps, showing the approach is not tied to one projection.

Submitted to the [Planet Tanager Open Data Competition](https://www.planet.com/pulse/announcing-the-tanager-open-data-competition/).
Imagery © 2025 Planet Labs PBC, [Tanager Open Data Catalog](https://www.planet.com/data/stac/browser/open-data/tanager-core-imagery/catalog.json),
CC BY 4.0. Code Apache 2.0.

## What this is

Web maps of satellite data normally serve prerendered image tiles, which fixes
the band, colormap, and value range when the tiles are produced and discards
the physical values. Working with the spectral dimension of a Tanager scene has
therefore required downloading a multi-gigabyte granule and opening it in a
desktop environment.

Here each ortho_sr granule is converted once into a multiscale Zarr v3 store on
static cloud hosting, and the browser renders the data itself. The page fetches
raw float32 reflectance chunks over HTTP byte ranges and draws them on the GPU
through [`leaflet-zarr-gl`](https://github.com/Originaljsx/leaflet-zarr-gl)
(vendored here as `zarr-gl/`), so the displayed wavelength, colormap, and value
range respond instantly with no server involved:

- A wavelength slider covers all 426 bands (376 to 2499 nm); changing bands
  refetches only that band's chunks. Presets jump to diagnostic features.
- Clicking any pixel plots the full 426-band spectrum, read from a
  spectral-major copy of the cube kept on the native 30 m UTM grid, so the
  plotted numbers are exactly the values Planet delivered. Up to three points
  are kept, marked on the map in the colors of their traces, and each plot
  shows the xarray snippet that reproduces it.

## The 3D data cube

Because rendering happens on the client GPU, the viewer can offer tools that
tile-based visualization cannot. The main one is an interactive 3D data cube in
the style of [HyperCoast](https://hypercoast.org)'s `image_cube`, which
normally requires PyVista and the downloaded granule.

Drawing a rectangle on the map streams every band of that region and
volume-renders it with wavelength as the vertical axis (`cube-gl/`). The cube
can be rotated and zoomed, displayed as a composited volume with threshold and
density controls, as a maximum-intensity projection, or as orthogonal slices,
clipped to a wavelength range, and scrubbed through with a cutting plane to
watch absorption features appear band by band. A rectangle larger than 256
cells per side keeps its full drawn extent and is stride-sampled rather than
trimmed.

## Store layout

The store holds the cube twice, with transposed chunk layouts, because
rendering a band and reading a spectrum want opposite things:

| access | group | chunks | cost |
| --- | --- | --- | --- |
| draw band *i* on the map | `0/`, `1/`, `2/` (multiscale pyramid) | `(1, 256, 256)` | ~190 KB per tile |
| read pixel *(x, y)*'s spectrum | `spectra/` (native UTM grid) | `(426, 16, 16)` | ~280 KB for all 426 bands |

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

The render pyramid is reprojected for the map; the `spectra/` group stays on
the delivered UTM grid and is never resampled. Both use float32 with `NaN` as
the Zarr fill value, which the fragment shader discards with a `raw != raw`
test. Because the store holds physical values rather than baked images, the
same store serves numerical analysis in xarray as well as the viewer.

## From Planet's delivery to this store

The scenes were downloaded from the Tanager Open Data Catalog as ortho_sr HDF5
granules and converted to the layout above. The original conversion tooling
predates this repository; `tools/make_gl_store.py` is a clean, tested reference
implementation of the same pipeline. Point it at a `(band, y, x)` reflectance
cube and it writes the dual-layout multiscale store the viewer reads,
attributes included. `tools/README.md` walks through each stage.

## Running locally

```bash
python -m http.server 8000
# open http://localhost:8000/tanager-mining-gl.html
```

The pages try a store sitting next to themselves first
(`./tanager_mining_4326.zarr`, a symlink is fine) and fall back to the public
CloudFront copies. `?store=<url>` overrides both, so the same page can be
pointed at any store with this layout.

## Repository map

| path | contents |
| --- | --- |
| `tanager-mining-gl.html` | Singrauli viewer (EPSG:4326), the primary demonstration |
| `tanager-leaflet-gl.html` | polar-stereographic viewer (EPSG:3413) |
| `zarr-gl/` | vendored [`leaflet-zarr-gl`](https://github.com/Originaljsx/leaflet-zarr-gl): chunk fetch, cache, per-fragment reprojection |
| `cube-gl/` | WebGL2 volume renderer for the 3D data cube |
| `zarr-maps/` | colormap builder (built bundle) |
| `tools/` | reference conversion pipeline: ortho_sr HDF5 to dual-layout Zarr |

## Credits

- Imagery: © 2025 Planet Labs PBC, Tanager Open Data Catalog, CC BY 4.0.
  Scenes `20250305_053421_32_4001` (Singrauli) and `20250516_132954_74_4001`.
- The data cube follows the visualization concept of
  [HyperCoast](https://hypercoast.org)'s `image_cube`.
- Code: Apache 2.0, see [LICENSE](LICENSE).
