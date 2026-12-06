// Every look parameter lives here as data. Add further looks next to w3.
export const LOOKS = {
  w3: {
    id: 'w3',
    name: 'Modellstadt',
    ground: {
      // index order follows grids.json cover classes
      cover: {
        'none': null,
        'tree cover': '#6fbf5a',
        'shrubland': '#a9cf7e',
        'grassland': '#9bd67a',
        'cropland': '#c3dc86',
        'built-up': '#ece6d8',
        'bare': '#f0dfb0',
        'water': '#56b6ea',
        'wetland': '#8fd0c0'
      },
      water: '#56b6ea',
      upscale: 3,
      wash: { color: '#eef0f2', amount: 0.78 },
      base: '#eef0f2',
      edgeFade: 0.05,
      photoFade: { far: 0.03, context: 0.05, city: 0.08, core: 0.04, oldtown: 0.04 },
      // East of this longitude white pixels of the sharper aerial photos count as "no photo" (the survey ends offshore).
      seaLon: -0.335,
      // Open sea on the aerial ground, close to the dark water at the outer edge of the aerial photos.
      aerialSea: '#213d4b'
    },
    roads: {
      minor: '#fbfaf6',
      major: '#fff3c4',
      majorMaxClass: 3,
      skip: [10, 12, 13, 14, 15],
      waterwayWidth: 8,
      endExtend: 0.3,
      maxSegment: 900
    },
    buildings: {
      wall: '#f4ecdc',
      wallBaseDarken: 0.14,
      roofLow: ['#d9825f', '#cf7654', '#e08e69'],
      roofMid: ['#e9e2d3', '#dcd6c8'],
      roofHigh: '#f2f5f8',
      lowMax: 10,
      midMax: 30,
      roughness: 0.95,
      // Where the roof colour comes from:
      //   'height'  by building height (lowMax, midMax)
      //   'photo'   the roof group the saved aerial photo shows at the building (tile, light, plain), drawn in
      //             the same colours; the height rule stays for buildings in shadow or outside the photos
      roofFrom: 'height',
      photo: { minLuma: 70, tileRedOverBlue: 30, tileRedOverGreen: 14, lightLuma: 165, lightSpread: 34 }
    },
    trees: {
      colors: ['#5faf4c', '#6dbb58', '#55a34a', '#7cc566'],
      radius: 0.42,
      center: 0.6,
      every: 1,
      // Performance: trees are drawn per ground cell (only cells in view), and cells far from the camera draw a share.
      chunk_m: 1200,
      thinNear_m: 3000,
      thinFar_m: 12000,
      farShare: 0.4
    },
    light: {
      sun: { color: '#ffe4bd', intensity: 2.9, azimuthDeg: 225, elevationDeg: 35 },
      hemi: { sky: '#cfe2ff', ground: '#f0e6d2', intensity: 2.4 },
      shadow: { mapSize: 4096, sideFactor: 1.3, min: 800, max: 14000, radius: 2.5, bias: -0.0001, normalBiasTexels: 1.5 }
    },
    sky: { horizon: '#f3ede2', zenith: '#a9cdf0' },
    fog: { color: '#f3ede2', near: 2.2, far: 9 },
    camera: { fov: 36.87, nearDiv: 60, farMul: 40 },
    post: {
      // MSAA samples of the composer; SMAA runs in any case. 4 together with N8AO cost frame rate in the test (?msaa=4 overrides).
      multisampling: 0,
      // Ambient occlusion with a radius in screen pixels. Strength and radius follow the camera distance:
      // close up the blocks and street canyons get depth, city-wide the built area stays light.
      // (A constant 3 / 22 px laid a grey veil over the whole city in the city-wide views.)
      ao: {
        near: { distance: 1800, intensity: 3, radiusPx: 22 },
        far: { distance: 6500, intensity: 1.5, radiusPx: 14 },
        falloff: 0.6, color: '#566283', halfRes: true, quality: 'performance'
      },
      // tilt shift blur: [value at pitch 45 and below, value at pitch 72 and above]
      tilt: { blur: [0.025, 0.11], taper: 0.5, samples: 12 },
      saturation: 0.14
    },
    flood: {
      river: { color: '#2f8fff', alphaMin: 0.35, alphaPerM: 0.22, alphaMax: 0.82 },
      coast: { color: '#22c7b8', alphaMin: 0.35, alphaPerM: 0.22, alphaMax: 0.82 },
      upscale: 4,
      height: 0.6
    }
  }
};

// Sources that do not belong to one look.
export const SOURCES = {
  // Aerial photo tiles: PNOA (and Sentinel-2 at small scales), IGN Spain, WMTS, licence CC BY 4.0 scne.es.
  // No account and no key. Tiles are only requested on the aerial ground in close views (?tiles=0 switches them off).
  photoTiles: {
    url: 'https://www.ign.es/wmts/pnoa-ma?layer=OI.OrthoimageCoverage&style=default&tilematrixset=GoogleMapsCompatible&Service=WMTS&Request=GetTile&Version=1.0.0&Format=image/jpeg&TileMatrix={z}&TileCol={x}&TileRow={y}',
    minZoom: 15, // below this level the saved photos are as sharp as the screen
    maxZoom: 19,
    radiusFactor: 1.4, // tiles cover a square of this many camera distances around the point the camera looks at
    maxRadius_m: 2600,
    maxTiles: 81,
    maxLoading: 8,
    cache: 260,
    fade_s: 0.25,
    renderOrder: -25 // above the saved photos, below the painted ground
  }
};

export const SCENES = {
  today: { view: { longitude: -0.372, latitude: 39.462, zoom: 11.7, pitch: 48, bearing: -20 }, flood: 'none' },
  riverbed: { view: { longitude: -0.355, latitude: 39.461, zoom: 13.8, pitch: 64, bearing: -40 }, flood: 'river' },
  coast: { view: { longitude: -0.327, latitude: 39.458, zoom: 12.9, pitch: 58, bearing: 24 }, flood: 'coast' },
  oldtown: { view: { longitude: -0.3755, latitude: 39.4745, zoom: 16.1, pitch: 75, bearing: -28 }, flood: 'none' }
};
