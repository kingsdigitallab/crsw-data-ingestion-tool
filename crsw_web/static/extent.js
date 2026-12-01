// The dataset page: "Show map" under "Where the files are". Nothing is
// fetched from outside this service until the button is pressed: the
// map library is this service's own copy (static/vendor/maplibre), and
// only the background comes from OpenFreeMap, which then sees the
// viewer's network address and the area looked at (/privacy says so).
// Without script, or if anything fails, the table of boxes is still there.
(function () {
  "use strict";
  var holder = document.getElementById("extent-map");
  var button = document.getElementById("show-map");
  if (!holder || !button) { return; }
  var boxes;
  try { boxes = JSON.parse(holder.dataset.boxes); } catch (e) { return; }
  if (!Array.isArray(boxes) || !boxes.length) { return; }
  var base = "/static/vendor/maplibre/";
  var colour = "#b3541e";
  button.hidden = false;

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement("script");
      s.src = src;
      s.onload = resolve;
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  function feature(box, i) {
    var w = box.bbox[0], s = box.bbox[1], e = box.bbox[2], n = box.bbox[3];
    // A file holding one point has a box with no size: drawn as a dot.
    var geometry = (w === e && s === n)
      ? { type: "Point", coordinates: [w, s] }
      : { type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]] };
    return { type: "Feature", id: i, properties: { member: box.member }, geometry: geometry };
  }

  function draw() {
    var lib = window.maplibregl;
    lib.setWorkerUrl(base + "maplibre-gl-csp-worker.js");
    var west = Math.min.apply(null, boxes.map(function (b) { return b.bbox[0]; }));
    var south = Math.min.apply(null, boxes.map(function (b) { return b.bbox[1]; }));
    var east = Math.max.apply(null, boxes.map(function (b) { return b.bbox[2]; }));
    var north = Math.max.apply(null, boxes.map(function (b) { return b.bbox[3]; }));
    holder.hidden = false;
    var map = new lib.Map({
      container: holder,
      style: holder.dataset.style,
      bounds: [[west, south], [east, north]],
      fitBoundsOptions: { padding: 40, maxZoom: 12 }
    });
    map.addControl(new lib.NavigationControl({ showCompass: false }));
    map.on("load", function () {
      map.addSource("files", {
        type: "geojson",
        data: { type: "FeatureCollection", features: boxes.map(feature) }
      });
      map.addLayer({ id: "file-fill", type: "fill", source: "files",
                     filter: ["==", ["geometry-type"], "Polygon"],
                     paint: { "fill-color": colour, "fill-opacity": 0.12 } });
      map.addLayer({ id: "file-line", type: "line", source: "files",
                     filter: ["==", ["geometry-type"], "Polygon"],
                     paint: { "line-color": colour, "line-width": 2 } });
      map.addLayer({ id: "file-point", type: "circle", source: "files",
                     filter: ["==", ["geometry-type"], "Point"],
                     paint: { "circle-color": colour, "circle-radius": 6,
                              "circle-stroke-color": "#ffffff", "circle-stroke-width": 2 } });
      ["file-fill", "file-point"].forEach(function (layer) {
        map.on("mouseenter", layer, function () { map.getCanvas().style.cursor = "pointer"; });
        map.on("mouseleave", layer, function () { map.getCanvas().style.cursor = ""; });
      });
      // A click names every file whose box holds that spot.
      map.on("click", function (ev) {
        var hits = map.queryRenderedFeatures(ev.point, { layers: ["file-fill", "file-point"] });
        if (!hits.length) { return; }
        var list = document.createElement("ul");
        list.className = "extent-names";
        var seen = {};
        hits.forEach(function (f) {
          if (seen[f.properties.member]) { return; }
          seen[f.properties.member] = true;
          var item = document.createElement("li");
          item.textContent = f.properties.member;      // a file name: text, never markup
          list.appendChild(item);
        });
        new lib.Popup({ maxWidth: "320px" }).setLngLat(ev.lngLat).setDOMContent(list).addTo(map);
      });
    });
  }

  button.addEventListener("click", function () {
    button.disabled = true;
    button.textContent = "Loading the map…";
    var css = document.createElement("link");
    css.rel = "stylesheet";
    css.href = base + "maplibre-gl.css";
    document.head.appendChild(css);
    loadScript(base + "maplibre-gl-csp.js").then(function () {
      draw();
      button.hidden = true;
    }).catch(function () {
      holder.hidden = true;
      button.disabled = false;
      button.textContent = "The map could not be loaded. Try again";
    });
  });
}());
