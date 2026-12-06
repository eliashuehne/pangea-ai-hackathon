"""Browser-ready products of airborne LiDAR point clouds (worker only).

* ``tiles.build_tileset``: a 3D Tiles 1.0 point-cloud tileset (pnts, ECEF) from RGB
  LAZ tiles, for the twin's LiDAR base world (3d-tiles-renderer in web/).
* ``dtm.ground_grid``: a terrain grid from the ground points (class 2) in the format
  of the city ``grids`` part, key ``elevation``.

Needs the ``lidar`` dependency group (numpy, laspy with lazrs, pyproj, py3dtiles),
which the worker image installs. The API and the analysis modules do not import it.
"""
