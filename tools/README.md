# The conversion pipeline

Planet delivers Tanager `ortho_sr` as an HDF5 granule: a `(426, y, x)` surface
reflectance cube on a UTM grid, with per-band wavelengths. The viewers in this
repo read a Zarr v3 store instead, for one reason: **HTTP range requests make
every chunk independently addressable**, so a static bucket becomes a
random-access hyperspectral API.

The published stores were produced in two stages by tooling (`tanager_ic`)
that predates this repo; `make_gl_store.py` here is a clean reference
implementation of the same output layout.

## Stage 1 — ingest to a versioned cube

The granule was ingested into an [Icechunk](https://icechunk.io) repository
(transactional Zarr): reflectance kept float32 with `NaN` fill, wavelengths
and the good-band mask carried as coordinates, UTM grid preserved untouched.

## Stage 2 — export shaped for the viewer (`make_gl_store.py`)

The export answers the two access patterns a hyperspectral viewer has, with
two copies of the cube whose chunk layouts are transposed:

1. **Render pyramid** (`0/`, `1/`, `2/`): chunks `(1, 256, 256)` — one band
   per chunk so a map tile is one small fetch (~190 KB). Overviews are 2× and
   4× NaN-aware means, so masked pixels never bleed into their neighbours.
   For the Singrauli store the pyramid was reprojected to EPSG:4326 at
   0.00027° (~the native 30 m GSD); for the EPSG:3413 store, to 32 m polar
   stereographic.
2. **Spectra group** (`spectra/`): chunks `(426, 16, 16)` — every band of a
   16×16 pixel neighbourhood in one chunk, on the **native UTM grid, never
   resampled**. One click = one fetch = the exact values Planet delivered.
   The drawn-box 3D image cube reads this group too: a 96×96 box is a few
   dozen chunk reads instead of 426 band reads.

Root attributes carry everything the viewer needs to be store-driven rather
than hard-coded: `multiscales` (OME-NGFF style datasets list), `variable`,
`epsg` + `proj4` (the click handler projects lon/lat with this), wavelengths,
`good_wavelengths`, a `clim_hint` for the initial color stretch, and
`spectra_group` naming the spectral-major copy.

## Reproducing

```bash
pip install zarr numpy h5py pyproj        # xarray optional, for non-HDF5 input
python tools/make_gl_store.py granule.h5 out.zarr \
    --epsg 32644 --h5-data <path/to/reflectance> --h5-wavelengths <path/to/wavelength_nm>
python -m http.server 8000
# open http://localhost:8000/tanager-mining-gl.html?store=./out.zarr
```

Dataset paths inside the HDF5 vary by delivery; list them with
`python -c "import h5py,sys; h5py.File(sys.argv[1]).visit(print)" granule.h5`.
Reprojection of the render pyramid (when the target CRS differs from the
grid's UTM) is done before this script with standard tooling (`rioxarray`
`reproject`, nearest for reflectance) — the spectra group must stay on the
native grid.
