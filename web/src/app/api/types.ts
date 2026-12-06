// Mirrors backend/twin_api/projects_api.py and backend/twin_api/sources.py.
// Examples: contracts/examples/project-*.json, receipt-list.json, layer-list.json, number-list.json.

export type ProjectStatus =
  | "new"
  | "locating"
  | "not_found"
  | "located"
  | "importing"
  | "ready"
  | "failed";

export type JobState = "queued" | "running" | "succeeded" | "failed";

// Example: contracts/examples/project-list.json. The fixture source leaves the summary fields null.
export interface ProjectSummary {
  id: string;
  name: string;
  boundary_ref: string | null;
  status: ProjectStatus;
  revision: number | null;
  country?: string | null;
  residents?: number | null;
  hazards_passing?: number | null;
  hazards_minimum?: number | null;
  check_call_id?: string | null;
  message?: string | null;
  updated_at?: string | null;
  job?: JobProgress | null;
  thumbnail?: string | null; // href of the 3D preview of the current revision
  thumbnail_build?: string | null; // deployed build the preview was captured on
}

export interface JobProgress {
  kind: "locate" | "import" | string;
  state: JobState;
  step: string | null;
  steps_done: number;
  steps_total: number;
  message: string | null;
}

export interface ProjectList {
  projects: ProjectSummary[];
}

export interface CityQuery {
  name: string;
  country?: string | null;
  admin_level?: number | null;
}

export interface ProjectCreate {
  name: string;
  city: CityQuery;
  auto_import?: boolean;
}

export interface ImportDataset {
  id: string;
  category: string;
  title: string;
  status: "planned" | "candidate" | "unavailable" | "downloading" | "downloaded" | "imported" | "skipped";
  source: string | null;
  url: string | null;
  receipt_ids: string[];
}

export interface ImportProgress {
  phase: "discovery" | "download" | "ingest" | "complete";
  total: number;
  completed: number;
  datasets: ImportDataset[];
  catalogues: { title: string; url: string }[];
  preview_lines?: Record<string, number[][][]>;
}

export type CityBoundary =
  | { type: "Polygon"; coordinates: number[][][] }
  | { type: "MultiPolygon"; coordinates: number[][][][] };

export interface Job {
  id: string;
  project_id: string;
  kind: "locate" | "import" | string;
  state: JobState;
  step: string | null;
  steps_done: number;
  steps_total: number;
  import_progress?: ImportProgress | null;
  message: string | null;
  revision: number | null;
  created_at: string;
  updated_at: string;
}

export interface Place {
  ref: string;
  display_name: string;
  country?: string | null;
  admin_level?: number | null;
  area_km2?: number | null;
  bbox?: number[] | null;
  call_id?: string | null;
}

export interface HazardCheck {
  layer: string;
  title: string;
  modelled: boolean | null;
  meets_threshold: boolean | null;
  city_wide: boolean | null;
  residents_in_zone: number | null;
  zone_share: number | null;
  reason: string | null;
}

export interface CityCheck {
  call_id: string;
  data_version: string | null;
  residents: number | null;
  population_passes: boolean | null;
  population_minimum: number | null;
  hazards_passing: number | null;
  hazards_minimum: number | null;
  hazards_pass: boolean | null;
  hazards: HazardCheck[];
}

export interface ProjectDetail {
  id: string;
  name: string;
  boundary_ref: string | null;
  status: ProjectStatus;
  revision: number | null;
  query: CityQuery | null;
  place: Place | null;
  check: CityCheck | null;
  message: string | null;
  latest_job: Job | null;
  boundary_preview?: CityBoundary | null;
}

export interface Receipt {
  call_id: string;
  tool: string;
  args: Record<string, unknown>;
  data_version: string | null;
  summary: string | null;
  ts_utc: string | null;
}

export interface ReceiptList {
  receipts: Receipt[];
}

export interface LayerInfo {
  key: string;
  title: string;
  receipt_ids: string[];
  available: boolean;
}

export interface LayerList {
  source: string;
  layers: LayerInfo[];
}

export interface NumberEntry {
  id: string;
  value: number | string | null;
  unit: string;
  text: string;
  verified: boolean;
  call_id: string | null;
  data_version?: string | null;
  source: Record<string, unknown>;
}

export interface NumberList {
  source: string;
  numbers: NumberEntry[];
}

export interface ComparedSource {
  label: string;
  kind: string;
  role: string;
  resolution: string | null;
  call_ids: string[];
}

export interface ComparisonSpot {
  lon: number;
  lat: number;
  values: number[];
  gap: number;
}

export interface Comparison {
  key: string;
  item: string;
  quantity: string;
  unit: string;
  method: string;
  sources: ComparedSource[];
  tolerance: number;
  tolerance_note: string;
  verdict: "agree" | "partial" | "disagree" | "not_comparable" | string;
  metrics: Record<string, number>;
  worst: ComparisonSpot[];
  note: string | null;
  receipt_ids: string[];
}

export interface InventorySource {
  kind: string;
  label: string;
  license: string | null;
  attribution: string | null;
  call_ids: string[];
}

export interface InventoryItem {
  key: string;
  title: string;
  status: string;
  summary: string | null;
  details: string[];
  sources: InventorySource[];
  layer_keys: string[];
  asset_keys: string[];
  bytes: number | null;
  comparisons?: Comparison[];
  dataset_ids?: string[];
}

export interface Inventory {
  source?: string;
  revision: number | null;
  data_version: string | null;
  topics: { key: string; title: string; items: InventoryItem[] }[];
  /** The checklist categories of twin_api.city_datasets, for the coverage tiles. */
  categories?: { title: string; dataset_ids: string[]; dataset_titles: string[] }[];
}

export interface ProjectAsset {
  key: string;
  kind: string;
  title: string;
  media_type: string;
  bytes: number;
  sha256: string;
  receipt_ids: string[];
  meta: {
    cell_m?: number | null;
    width?: number;
    height?: number;
    crs?: string;
    nodata?: string | number | null;
    extent?: { west: number; south: number; east: number; north: number };
    bands?: { layer: string; unit: string | null; aggregation: string | null }[];
  };
  href: string;
}

export interface AssetList {
  assets: ProjectAsset[];
}

export interface JobList {
  jobs: Job[];
}

// Mirrors backend/twin_api/places.py. Example: contracts/examples/place-suggestions.json.
export interface PlaceSuggestion {
  name: string;
  country: string;
  country_code: string;
  region: string | null;
  population: number;
  lat: number;
  lon: number;
}

export interface PlaceSuggestionList {
  suggestions: PlaceSuggestion[];
}

// Mirrors backend/twin_api/admin/api.py. Examples: contracts/examples/admin-*.json.
export type StorageGroup = "jobs" | "revisions" | "map" | "numbers" | "receipts" | "city" | "files" | "history" | "other";

export interface ProjectStorage {
  id: string;
  name: string;
  status: ProjectStatus;
  current_revision: number | null;
  created_at: string;
  updated_at: string;
  revisions: number;
  commits: number;
  row_bytes: number;
  files: number;
  file_bytes: number;
  shared_file_bytes: number;
  total_bytes: number;
  tables: { table: string; group: StorageGroup; rows: number; bytes: number }[];
  last_job: { kind: string; state: string; step: string | null; message: string | null; updated_at: string } | null;
}

export interface ServerStatus {
  disk: AdminOverview["store"]["disk"];
  queue: AdminOverview["queue"];
}

export interface AdminOverview {
  login: string | null;
  projects: ProjectStorage[];
  database: { bytes: number; tables: { name: string; bytes: number; rows_estimate: number | null }[] };
  store: {
    files: number;
    bytes: number;
    unused_files: number;
    unused_bytes: number;
    disk: { total: number; used: number; free: number } | null;
  };
  queue: { available: boolean; jobs: Record<string, number>; workers_alive: number | null };
  last_pangeai_call: string | null;
}

export interface AdminDeleteResult {
  project_id: string;
  removed_files: number;
  freed_bytes: number;
  kept_files: number;
}

export interface AdminCleanupResult {
  removed_files: number;
  freed_bytes: number;
  kept_files: number;
}

export type LlmProviderId = "nvidia" | "nous";

export interface LlmProviderOption {
  id: LlmProviderId;
  label: string;
  default_model: string;
  models: string[];
  key_env: string;
}

export interface SaveCityLlmSettings {
  provider: LlmProviderId;
  model: string;
  providers: LlmProviderOption[];
}

export interface SaveCityLlmUpdate {
  provider: LlmProviderId;
  model: string;
}
