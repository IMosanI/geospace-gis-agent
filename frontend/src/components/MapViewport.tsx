import {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
} from "react";
import * as maplibregl from "maplibre-gl";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import type { FeatureCollection, MapData, Position, RasterResult } from "../types";
import { INITIAL_CENTER } from "../types";
import { assetUrl } from "../lib/api";
import { dataBounds } from "../lib/workflow";

maplibregl.setWorkerUrl(maplibreWorkerUrl);
export type MapHandle = {
  resetView: () => void;
  fitResult: (feature: MapData) => void;
  focusPoint: (point: Position) => void;
};
type Props = {
  point: Position | null;
  artifact: MapData | null;
  raster: RasterResult | null;
  inputData: FeatureCollection | null;
  showInput: boolean;
  showPoint: boolean;
  showBuffer: boolean;
  onSelect: (point: Position) => void;
  onMetrics: (coordinate: Position | null, zoom: number) => void;
  picking: boolean;
  onUserNavigate: () => void;
};
const empty = { type: "FeatureCollection" as const, features: [] };

export const MapViewport = forwardRef<MapHandle, Props>(function MapViewport(
  {
    point,
    artifact,
    raster,
    inputData,
    showInput,
    showPoint,
    showBuffer,
    onSelect,
    onMetrics,
    picking,
    onUserNavigate,
  },
  ref,
) {
  const container = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const mapReady = useRef(false);
  const rasterIdentity = useRef("");
  const pendingFit = useRef<MapData | null>(null);
  const fitFrame = useRef<number | null>(null);
  const callbacks = useRef({ onSelect, onMetrics, picking, onUserNavigate });
  const data = useRef({
    point,
    artifact,
    raster,
    inputData,
    showInput,
    showPoint,
    showBuffer,
  });
  callbacks.current = { onSelect, onMetrics, picking, onUserNavigate };
  data.current = {
    point,
    artifact,
    raster,
    inputData,
    showInput,
    showPoint,
    showBuffer,
  };
  const sync = () => {
    const map = mapRef.current;
    if (!map || !mapReady.current) return;
    const shown=data.current.showBuffer ? data.current.raster : null;
    const identity=shown?JSON.stringify([shown.raster.id,shown.preview.url,shown.preview.bounds,shown.raster.version]):'';
    if (rasterIdentity.current!==identity) {
      if(map.getLayer('raster-result'))map.removeLayer('raster-result');
      if(map.getSource('raster-result'))map.removeSource('raster-result');
      rasterIdentity.current=identity;
      if(shown){const [w,s,e,n]=shown.preview.bounds;
        map.addSource('raster-result',{type:'image',url:assetUrl(shown.preview.url),coordinates:[[w,n],[e,n],[e,s],[w,s]]});
        map.addLayer({id:'raster-result',type:'raster',source:'raster-result',paint:{'raster-opacity':0.85,'raster-fade-duration':0}},'input-data-fill');
      }
    }
    (
      map.getSource("selected-point") as maplibregl.GeoJSONSource | undefined
    )?.setData(
      data.current.point && data.current.showPoint
        ? {
            type: "FeatureCollection",
            features: [
              {
                type: "Feature",
                properties: {},
                geometry: { type: "Point", coordinates: data.current.point },
              },
            ],
          }
        : empty,
    );
    (
      map.getSource("buffer-result") as maplibregl.GeoJSONSource | undefined
    )?.setData(
      data.current.artifact && data.current.showBuffer
        ? data.current.artifact
        : empty,
    );
    (
      map.getSource("input-data") as maplibregl.GeoJSONSource | undefined
    )?.setData(
      data.current.showInput && data.current.inputData
        ? data.current.inputData
        : empty,
    );
  };
  const cancelPendingFit = () => {
    pendingFit.current = null;
    if (fitFrame.current !== null) cancelAnimationFrame(fitFrame.current);
    fitFrame.current = null;
  };
  const applyPendingFit = () => {
    const map = mapRef.current;
    const feature = pendingFit.current;
    if (!map || !mapReady.current || !feature) return;

    // Measure the committed dock layout before calculating camera bounds.
    map.resize();
    const extent = dataBounds(feature);
    cancelPendingFit();
    if (extent) {
      const bounds = new maplibregl.LngLatBounds(
        [extent[0], extent[1]],
        [extent[2], extent[3]],
      );
      map.fitBounds(bounds, {
        padding: Math.min(
          64,
          map.getContainer().clientWidth / 5,
          map.getContainer().clientHeight / 5,
        ),
        maxZoom: 13,
        duration: 650,
      });
    }
  };
  useLayoutEffect(() => {
    applyPendingFit();
  });
  useImperativeHandle(
    ref,
    () => ({
      resetView: () => {
        cancelPendingFit();
        mapRef.current?.flyTo({ center: INITIAL_CENTER, zoom: 10.5 });
      },
      focusPoint: (selected) => {
        cancelPendingFit();
        mapRef.current?.flyTo({
          center: selected,
          zoom: Math.max(mapRef.current.getZoom(), 12),
        });
      },
      fitResult: (feature) => {
        cancelPendingFit();
        pendingFit.current = feature;
        // Explicit locate actions may not cause a React commit or resize.
        fitFrame.current = requestAnimationFrame(() => {
          fitFrame.current = null;
          applyPendingFit();
        });
      },
    }),
    [],
  );
  useEffect(() => {
    if (!container.current) return;
    const map = new maplibregl.Map({
      container: container.current,
      center: INITIAL_CENTER,
      zoom: 10.5,
      minZoom: 2,
      attributionControl: false,
      style: {
        version: 8,
        sources: {
          osm: {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
            attribution: "© OpenStreetMap contributors",
          },
        },
        layers: [
          {
            id: "osm-base",
            type: "raster",
            source: "osm",
            paint: { "raster-saturation": -0.55 },
          },
        ],
      },
    });
    mapRef.current = map;
    map.addControl(
      new maplibregl.NavigationControl({ showCompass: true }),
      "top-right",
    );
    map.addControl(
      new maplibregl.AttributionControl({ compact: true }),
      "bottom-right",
    );
    map.on("load", () => {
      for (const [source, color] of [
        ["input-data", "#378bce"],
        ["buffer-result", "#dfa953"],
      ] as const) {
        map.addSource(source, { type: "geojson", data: empty });
        map.addLayer({
          id: source + "-fill",
          type: "fill",
          source,
          filter: ["==", ["geometry-type"], "Polygon"],
          paint: { "fill-color": color, "fill-opacity": 0.25 },
        });
        map.addLayer({
          id: source + "-line",
          type: "line",
          source,
          filter: [
            "in",
            ["geometry-type"],
            ["literal", ["Polygon", "LineString"]],
          ],
          paint: { "line-color": color, "line-width": 3 },
        });
        map.addLayer({
          id: source + "-points",
          type: "circle",
          source,
          filter: ["==", ["geometry-type"], "Point"],
          paint: {
            "circle-color": color,
            "circle-radius": 6,
            "circle-stroke-color": "#111",
            "circle-stroke-width": 1.5,
          },
        });
      }
      map.addSource("selected-point", { type: "geojson", data: empty });
      map.addLayer({
        id: "point-halo",
        type: "circle",
        source: "selected-point",
        paint: {
          "circle-radius": 11,
          "circle-color": "#252525",
          "circle-opacity": 0.6,
        },
      });
      map.addLayer({
        id: "point-core",
        type: "circle",
        source: "selected-point",
        paint: {
          "circle-radius": 5,
          "circle-color": "#fff",
          "circle-stroke-color": "#a66c24",
          "circle-stroke-width": 3,
        },
      });
      mapReady.current = true;
      sync();
      applyPendingFit();
    });
    const userNavigation = (event: maplibregl.MapMovementEvent) => {
      if (event.originalEvent) {cancelPendingFit(); callbacks.current.onUserNavigate();}
    };
    map.on("movestart", userNavigation);
    map.on("zoomstart", userNavigation);
    map.on("click", (event) =>
      callbacks.current.picking && callbacks.current.onSelect([event.lngLat.lng, event.lngLat.lat]),
    );
    map.on("mousemove", (event) =>
      callbacks.current.onMetrics(
        [event.lngLat.lng, event.lngLat.lat],
        map.getZoom(),
      ),
    );
    map.on("mouseout", () => callbacks.current.onMetrics(null, map.getZoom()));
    map.on("zoomend", () => callbacks.current.onMetrics(null, map.getZoom()));
    const observer = new ResizeObserver(() => {
      map.resize();
      applyPendingFit();
    });
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      cancelPendingFit();
      mapReady.current = false;
      rasterIdentity.current="";
      map.remove();
      mapRef.current = null;
    };
  }, []);
  useEffect(sync, [
    point,
    artifact,
    raster,
    inputData,
    showInput,
    showPoint,
    showBuffer,
    raster,
  ]);
  return (
    <div className={"map-viewport" + (picking ? " picking" : "")}>
      <div
        ref={container}
        className="map-canvas"
        role="application"
        aria-label="交互地图，选点模式下点击选择缓冲区中心点"
      />
    </div>
  );
});
