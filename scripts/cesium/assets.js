// Generated as vendor/cesium-assets.js by scripts/cesium/vendor.py.
// The browser build embeds the terrain workers. Give them a local base even
// when the script is inline and there is no Cesium.js URL to discover.
globalThis.CESIUM_BASE_URL = "./";
(() => {
  Cesium.CreditDisplay.cesiumCredit = new Cesium.Credit(
    '<a href="https://cesium.com/platform/cesiumjs/" target="_blank" rel="noopener noreferrer">CesiumJS</a>',
    true,
  );

  // Keep Cesium's full IAU 2006 XYS tables, including interpolation across
  // chunk boundaries. Decode only the requested 1,000-day chunks in memory.
  const chunks = /* XYS */ [];
  const xysFileUrlTemplate = {
    getDerivedResource({ templateValues }) {
      return {
        async fetchJson() {
          const raw = atob(chunks[templateValues[0]]);
          const bytes = Uint8Array.from(raw, (char) => char.charCodeAt(0));
          const data = new DataView(bytes.buffer);
          const samples = new Float64Array(bytes.length / 8);
          for (let i = 0; i < samples.length; i++) samples[i] = data.getFloat64(8 * i, true);
          return { samples };
        },
      };
    },
  };
  Cesium.CelestialFrameTransforms.iau2006XysData = new Cesium.Iau2006XysData({ xysFileUrlTemplate });
})();
