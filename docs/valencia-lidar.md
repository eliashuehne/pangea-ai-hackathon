# Import Valencia LiDAR from downloaded tiles

The Valencia worker imports PNOA third-coverage LAZ files from a local inbox. The worker uses the files as downloaded from CNIG and records each tile's catalog URL, checksum, attribution, and size. Keep the source files out of Git.

1. Open the [CNIG LiDAR catalog](https://centrodedescargas.cnig.es/CentroDescargas/lidar-tercera-cobertura), select municipality **València**, and use the browser download controls. The [pilot tile 725-4372](https://centrodedescargas.cnig.es/CentroDescargas/detalleArchivo?sec=12598875) covers the old town. For City of Arts and Sciences start with tile `727-4370`, and for the port start with `730-4369`. Expand to adjacent cells as needed for the tour. Use the 2023 VAL, H30, NPC02 RGB files.
2. Next to the files, create `manifest.json`. Add one entry per downloaded file. Copy the digits following `sec=` from each tile's CNIG catalog page.

   ```json
   {
     "files": [
       {"name": "PNOA-2023-VAL-725-4372-H30-NPC02.laz", "catalog_id": "12598875"}
     ]
   }
   ```

3. Copy the LAZ files to the worker's inbox under `TWIN_ASSET_ROOT/_inbox/valencia/`. The Compose default is `/app/assets/store/_inbox/valencia/`. For an existing Compose stack, copy the manifest last so a worker import sees complete inputs.

   ```sh
   docker compose exec worker mkdir -p /app/assets/store/_inbox/valencia
   docker compose cp /path/to/PNOA-2023-VAL-725-4372-H30-NPC02.laz worker:/app/assets/store/_inbox/valencia/
   docker compose cp /path/to/manifest.json worker:/app/assets/store/_inbox/valencia/
   ```

4. Import Valencia again from the web app. After the job succeeds, check `/api/v1/projects/valencia/city/tiles/lidar/tileset.json` for the point cloud and `/api/v1/projects/valencia/city/grids` for the `elevation` grid. Cells without surveyed ground points remain NoData. Check the job's skipped-stage message if the files are missing, invalid, or outside the city extent.

The worker accepts ETRS89 / UTM 30N RGB LAZ. The original tile and derived products are stored with source receipts. Catastro and orthophoto imports follow their existing paths.
