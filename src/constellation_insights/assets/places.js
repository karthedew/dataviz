// The bundled GeoNames rows arrive in descending population order. Keep that
// order for autocomplete ties and label priority in both Earth projections.
function createPlaceIndex({ cities, countries, regions }) {
  const byId = new Map();
  for (const row of cities) byId.set(row[0], row);
  const normalize = value => value.normalize("NFKD").toLowerCase()
    .replace(/\p{M}/gu, "").replace(/[^\p{L}\p{N}]+/gu, " ").trim();
  function place([id, name, lat, lon, population, code, capital]) {
    const country = countries[code.split(".")[0]] || "", region = regions[code] || "";
    const label = [name, region, country].filter(Boolean)
      .filter((part, i, parts) => part !== parts[i - 1]).join(", ");
    return { id, name, lat, lon, population, capital: !!capital, region, country, label };
  }
  function get(id) {
    const row = byId.get(Number(id));
    return row && place(row);
  }

  // Only prepare text keys when someone searches. A region's qualifiers are
  // shared by all its cities, including the short form "CO US".
  let keys;
  function prepareSearch() {
    const qualifiers = new Map();
    return cities.map(row => {
      const code = row[5];
      if (!qualifiers.has(code)) {
        const [iso, admin] = code.split(".");
        const country = [iso, countries[iso]].filter(Boolean).map(normalize);
        const region = [admin, regions[code]].filter(Boolean).map(normalize);
        const both = region.flatMap(r => country.map(c => r + " " + c));
        qualifiers.set(code, [...region, ...country, ...both]);
      }
      const name = normalize(row[1]), alias = row[7] && normalize(row[7]);
      return { row, names: alias && alias !== name ? [name, alias] : [name], where: qualifiers.get(code) };
    });
  }

  const pair = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))(?:\s*,\s*|\s+)([+-]?(?:\d+(?:\.\d*)?|\.\d+))$/;
  function search(query, limit = 8) {
    query = query.trim();
    if (!query || query.length > 256 || limit < 1) return [];
    const coords = query.match(pair);
    if (coords) {
      const lat = Number(coords[1]), lon = Number(coords[2]);
      if (Math.abs(lat) > 90 || Math.abs(lon) > 180) return [];
      const name = lat + ", " + lon;
      return [{ id: null, lat, lon, name, label: name, country: "", region: "", population: 0, capital: false }];
    }

    const [first, ...rest] = query.split(",");
    const head = normalize(first);
    if (!head) return [];
    const terms = head.split(" "), splits = [];
    // An explicit comma fixes the city boundary. Otherwise "New York NY"
    // can be a multi-word name followed by a state or country qualifier.
    for (let n = terms.length; n > 0; n--) {
      const city = terms.slice(0, n).join(" ");
      splits.push({ city, word: " " + city, qualifier: normalize([...terms.slice(n), ...rest].join(" ")) });
      if (rest.length) break;
    }
    keys ??= prepareSearch();
    const ranks = [[], [], []];
    for (const { row, names, where } of keys) {
      let best = ranks.length;
      for (const { city, word, qualifier } of splits) {
        for (const key of names) {
          const rank = key === city ? 0 : key.startsWith(city) ? 1 : key.includes(word) ? 2 : 3;
          if (rank < best && (!qualifier || where.some(k => k.startsWith(qualifier)))) best = rank;
        }
        if (best === 0) break;
      }
      if (best < ranks.length && ranks[best].length < limit) ranks[best].push(row);
      if (ranks[0].length >= limit) break;
    }
    return ranks.flat().slice(0, limit).map(place);
  }

  // Bounds prune expensive 3D projections at close range. Test in longitudes
  // relative to the western edge to handle both wrapped and unwrapped maps.
  function labels({ width, height, zoom = 2, project, bounds, worldWidth, avoid = [],
    selected, showLabels = true, measure = name => name.length * 8 }) {
    if (width < 16 || height < 24) return [];
    const [west, south, east, north] = bounds || [-180, -90, 180, 90];
    const span = Math.abs(east - west) >= 360 ? 360 : (east - west + 360) % 360;
    const limit = Math.max(1, Math.min(60, Math.floor(width * height / 16000)));
    const occupied = [...avoid], result = [];
    function add(lon, lat, row) {
      const p = project(lon, lat);
      if (!p || p.visible === false || !Number.isFinite(p.x) || !Number.isFinite(p.y)) return;
      let { x, y } = p;
      if (worldWidth > 0 && Number.isFinite(worldWidth)) {
        x += worldWidth * Math.round((width / 2 - x) / worldWidth);
      }
      if (x < 0 || x > width || y < 0 || y > height) return;
      const item = row ? place(row) : selected;
      const w = measure(item.name);
      const middle = Math.max(12, Math.min(height - 12, y));
      const positions = [[x + 9, middle], [x - 9 - w, middle]];
      // On a narrow phone the selected name can span more than half the
      // display. Keep its pin at the geographic anchor and move only the text.
      if (!row && height >= 60) {
        const above = y >= 30;
        const centered = Math.min(width - w - 3, Math.max(3, x - w / 2));
        positions.push([centered, y + (above ? -18 : 18)]);
      }
      for (const [textX, textY] of positions) {
        if (textX < 3 || textX + w > width - 3) continue;
        const left = Math.min(x - 6, textX - 4), right = Math.max(x + 6, textX + w + 4);
        const top = Math.min(y - 6, textY - 11), bottom = Math.max(y + 6, textY + 11);
        if (occupied.some(b => left < b.right && right > b.left && top < b.bottom && bottom > b.top)) continue;
        occupied.push({ left, right, top, bottom });
        result.push({ place: item, x, y, textX, textY, selected: !row });
        return;
      }
    }
    if (selected) add(selected.lon, selected.lat);
    if (!showLabels) return result;
    const minimum = [8000000, 6000000, 3000000, 1000000, 400000, 150000, 60000, 0];
    const threshold = minimum[Math.max(0, Math.min(7, Math.floor(zoom)))];
    for (const row of cities) {
      if (result.length >= limit || row[4] < threshold) break;
      const [id, , lat, lon] = row;
      if (id === selected?.id || lat < south || lat > north) continue;
      if (((lon - west) % 360 + 360) % 360 > span) continue;
      add(lon, lat, row);
    }
    return result;
  }
  return { get, search, labels };
}
