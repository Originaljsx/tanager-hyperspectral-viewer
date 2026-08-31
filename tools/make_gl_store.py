#!/usr/bin/env python3
"""Write the dual-chunk-layout Zarr v3 store the viewers read.

Reference implementation of the pipeline that produced the published stores
(the original `tanager_ic` tooling predates this repo). Input is any
``(band, y, x)`` float32 reflectance cube; output is:

    out.zarr/
      zarr.json                    multiscales -> "0","1","2" + viewer attributes
      0/<variable>                 chunks (1, 256, 256)   - one band per chunk
      1/ 2/                        2x / 4x NaN-aware mean overviews
      spectra/<variable>           chunks (nbands, 16, 16) - one spectrum per chunk
      */{x, y, wavelength, good_wavelengths}

The two copies answer opposite questions: the pyramid serves "show me band i"
(~190 KB per map tile), the spectra group serves "show me pixel (x,y)'s
spectrum" (~280 KB for all bands in one read). See the repo README.

Usage with a Planet Tanager ortho_sr HDF5 granule (dataset paths inside the
delivery vary by release - pass yours with --h5-data / --h5-wavelengths):

    python make_gl_store.py granule.h5 out.zarr --epsg 32644

Or from any xarray-openable cube with dims (wavelength|band, y, x):

    python make_gl_store.py cube.nc out.zarr --epsg 32644
"""

import argparse
import json
import warnings

import numpy as np
import zarr


def nan_mean_2x(a):
    """(z, y, x) -> (z, ceil(y/2), ceil(x/2)) NaN-aware 2x2 mean.

    Odd trailing rows/columns are NaN-padded to even first, so edge cells
    average over whatever real data they have rather than being dropped.
    """
    z, y, x = a.shape
    yp, xp = y + y % 2, x + x % 2
    if (yp, xp) != (y, x):
        padded = np.full((z, yp, xp), np.nan, dtype=np.float32)
        padded[:, :y, :x] = a
        a = padded
    core = a.reshape(z, yp // 2, 2, xp // 2, 2)
    with np.errstate(invalid="ignore"), warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)   # all-NaN cells stay NaN
        out = np.nanmean(core, axis=(2, 4), dtype=np.float32)
    return np.ascontiguousarray(out, dtype=np.float32)


def write_group(root, name, data, x, y, wavelength, good, variable, chunks):
    g = root.create_group(name)
    arr = g.create_array(
        variable,
        shape=data.shape,
        chunks=chunks,
        dtype="float32",
        fill_value=np.nan,
        dimension_names=("wavelength", "y", "x"),
    )
    arr[:] = data
    for cname, cdata in (("x", x), ("y", y), ("wavelength", wavelength),
                         ("good_wavelengths", good)):
        c = g.create_array(cname, shape=cdata.shape, dtype=cdata.dtype,
                           dimension_names=(cname if cname in ("x", "y") else "wavelength",))
        c[:] = cdata
    return g


def load_cube(path, h5_data, h5_wavelengths):
    """Return (data (band,y,x) float32 with NaN fill, x, y, wavelength_nm)."""
    if path.endswith((".h5", ".hdf5")):
        import h5py

        with h5py.File(path, "r") as f:
            if h5_data is None or h5_wavelengths is None:
                raise SystemExit(
                    "HDF5 input needs --h5-data and --h5-wavelengths dataset paths.\n"
                    "Inspect the granule with:  python -c \"import h5py,sys;"
                    " h5py.File(sys.argv[1]).visit(print)\" " + path
                )
            data = np.asarray(f[h5_data], dtype=np.float32)
            wl = np.asarray(f[h5_wavelengths], dtype=np.float64)
            fill = f[h5_data].attrs.get("_FillValue")
            if fill is not None:
                data[data == np.float32(fill)] = np.nan
        ny, nx = data.shape[1:]
        # geotransform must come from the granule / delivery metadata
        return data, np.arange(nx, dtype="f8"), np.arange(ny, dtype="f8"), wl
    import xarray as xr

    ds = xr.open_dataset(path)
    var = next(v for v in ds.data_vars if ds[v].ndim == 3)
    da = ds[var]
    band_dim = next(d for d in da.dims if d not in ("y", "x", "latitude", "longitude"))
    ydim = "y" if "y" in da.dims else "latitude"
    xdim = "x" if "x" in da.dims else "longitude"
    da = da.transpose(band_dim, ydim, xdim)
    wl = ds[band_dim].values.astype("f8") if band_dim in ds else np.arange(da.shape[0], dtype="f8")
    return (da.values.astype(np.float32), ds[xdim].values.astype("f8"),
            ds[ydim].values.astype("f8"), wl)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("src", help="ortho_sr HDF5 granule, or any xarray-openable (band,y,x) cube")
    p.add_argument("out", help="output store path, e.g. tanager_scene.zarr")
    p.add_argument("--variable", default="surface_reflectance")
    p.add_argument("--epsg", type=int, required=True, help="EPSG of the cube's grid")
    p.add_argument("--proj4", default=None, help="proj4 string (defaults from --epsg via pyproj)")
    p.add_argument("--levels", type=int, default=3, help="pyramid levels (default 3: 1x/2x/4x)")
    p.add_argument("--title", default=None)
    p.add_argument("--h5-data", default=None, help="HDF5 path of the (band,y,x) reflectance dataset")
    p.add_argument("--h5-wavelengths", default=None, help="HDF5 path of the wavelength (nm) dataset")
    args = p.parse_args()

    data, x, y, wl = load_cube(args.src, args.h5_data, args.h5_wavelengths)
    nb = data.shape[0]
    good = np.ones(nb, dtype="int8")

    proj4 = args.proj4
    if proj4 is None:
        try:
            from pyproj import CRS

            proj4 = CRS.from_epsg(args.epsg).to_proj4()
        except Exception:
            proj4 = f"EPSG:{args.epsg}"

    finite = data[np.isfinite(data)]
    clim = (np.percentile(finite, [2, 98]).tolist() if finite.size else [0.0, 1.0])

    root = zarr.open_group(args.out, mode="w")
    datasets = []
    level, lx, ly = data, x, y
    for i in range(args.levels):
        if i:
            level = nan_mean_2x(level)
            lx, ly = lx[::2], ly[::2]   # len(x[::2]) == ceil(len(x)/2) == level width
        write_group(root, str(i), level, lx, ly, wl, good, args.variable,
                    (1, 256, 256))
        datasets.append({"path": str(i), "scale": [1.0, float(2 ** i), float(2 ** i)]})

    # spectral-major copy: every band of one pixel in a single chunk
    write_group(root, "spectra", data, x, y, wl, good, args.variable,
                (nb, 16, 16))

    root.attrs.update({
        "multiscales": [{
            "name": args.variable, "type": "mean",
            "axes": [{"name": "wavelength"}, {"name": "y"}, {"name": "x"}],
            "datasets": datasets,
        }],
        "variable": args.variable,
        "epsg": args.epsg,
        "proj4": proj4,
        "resolution": float(abs(x[1] - x[0])) if len(x) > 1 else 1.0,
        "band_indices": list(range(nb)),
        "clim_hint": clim,
        "spectra_group": "spectra",
        **({"title": args.title} if args.title else {}),
    })
    print(json.dumps({"out": args.out, "shape": list(data.shape),
                      "levels": args.levels, "clim_hint": clim}, indent=2))


if __name__ == "__main__":
    main()
