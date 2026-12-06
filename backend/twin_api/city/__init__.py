"""City layers for the 3D twin: buildings, roads, trees, ground and hazard grids.

``build`` turns the PangeAI exports in ``data/raw/`` into compact files under
``data/city/<project>/`` that the data source serves at
``/api/v1/projects/{id}/city/{part}``. ``models`` holds their Pydantic models.
"""
