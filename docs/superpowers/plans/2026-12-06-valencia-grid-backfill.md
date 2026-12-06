# Keep Valencia grids available on PostGIS

1. Reproduce the missing grids through the PostGIS API and confirm the Valencia fixture and served city use the same boundary and frame.
2. Backfill missing grid keys for Valencia in a transaction. Preserve imported grids and synchronize the grid manifest.
3. Carry absent compatible grid keys forward during later imports. Test an updated grid, an omitted grid, and a changed project boundary against PostGIS.
