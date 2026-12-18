"use client";

import { importLibrary, setOptions } from "@googlemaps/js-api-loader";
import { useEffect, useRef, useState } from "react";
import type { Model } from "../lib/api";
import { Status } from "./ui";

type Coordinate = Model<"Coordinate">;
type MapPoint = Pick<Model<"Listing">, "id" | "name"> & {coordinates: Coordinate};
const india = {latitude: 22.8, longitude: 79.3};
const googleKey = process.env.NEXT_PUBLIC_GOOGLE_MAPS_KEY;
let googleConfigured = false;
const noPoints: MapPoint[] = [];

export function MapPanel({ items = noPoints, mode = "independent", pin, onPin, onListing, onGoogleStatus }: {
  items?: MapPoint[]; mode?: "google" | "independent"; pin?: Coordinate;
  onPin?: (point: Coordinate) => void; onListing?: (item: MapPoint) => void;
  onGoogleStatus?: (status: "SET" | "INVALID") => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const pinCallback = useRef(onPin);
  const listingCallback = useRef(onListing);
  const [failed, setFailed] = useState(false);
  const picking = !!onPin;
  useEffect(() => { pinCallback.current = onPin; listingCallback.current = onListing; }, [onPin, onListing]);
  useEffect(() => {
    if (!box.current) return;
    const node = box.current;
    let alive = true;
    let dispose: (() => void) | undefined;
    setFailed(false);

    if (mode === "google") {
      if (!googleKey) return;
      const auth = window as Window & {gm_authFailure?: () => void};
      const oldAuthFailure = auth.gm_authFailure;
      let rejected = false;
      const fail = () => { if (alive) { setFailed(true); onGoogleStatus?.("INVALID"); } };
      const authFailure = () => { rejected = true; oldAuthFailure?.(); fail(); };
      if (onGoogleStatus) auth.gm_authFailure = authFailure;
      const timer = onGoogleStatus ? window.setTimeout(fail, 12000) : undefined;
      if (!googleConfigured) {
        setOptions({key: googleKey});
        googleConfigured = true;
      }
      void Promise.all([importLibrary("maps"), importLibrary("marker")]).then(([maps, markers]) => {
        if (!alive) return;
        const map = new maps.Map(node, { center: {lat: india.latitude, lng: india.longitude}, zoom: 5,
          mapId: process.env.NEXT_PUBLIC_GOOGLE_MAP_ID || "DEMO_MAP_ID", streetViewControl: false, mapTypeControl: false,
          fullscreenControl: false });
        const tiles = onGoogleStatus && google.maps.event.addListenerOnce(map, "tilesloaded", () => {
          window.clearTimeout(timer);
          if (alive && !rejected) onGoogleStatus("SET");
        });
        const bounds = new google.maps.LatLngBounds();
        const rendered = items.map((item) => {
          const point = {lat: item.coordinates.latitude, lng: item.coordinates.longitude};
          bounds.extend(point);
          const marker = new markers.AdvancedMarkerElement({map, position: point, title: item.name, gmpClickable: true});
          const listener = marker.addListener("click", () => listingCallback.current?.(item));
          return {marker, listener};
        });
        if (items.length === 1) { map.setCenter(bounds.getCenter()); map.setZoom(13); }
        else if (items.length) map.fitBounds(bounds, 50);
        const clearGoogle = dispose;
        dispose = () => { clearGoogle?.(); tiles?.remove(); rendered.forEach(({marker, listener}) => { listener.remove(); marker.map = null; }); node.replaceChildren(); };
      }).catch(fail);
      dispose = () => {
        window.clearTimeout(timer);
        if (auth.gm_authFailure === authFailure) auth.gm_authFailure = oldAuthFailure;
      };
    } else {
      void import("leaflet").then((leaflet) => {
        if (!alive) return;
        const center = pin ?? items[0]?.coordinates ?? india;
        const map = leaflet.map(node).setView([center.latitude, center.longitude], pin || items.length ? 12 : 5);
        const tiles = leaflet.tileLayer(process.env.NEXT_PUBLIC_MAP_TILES || "https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
          attribution: process.env.NEXT_PUBLIC_MAP_ATTRIBUTION || '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>',
        }).addTo(map);
        let errors = 0;
        tiles.on("tileerror", () => { errors += 1; if (alive && errors >= 4) setFailed(true); });
        tiles.on("tileload", () => { if (alive && errors) { errors = 0; setFailed(false); } });
        for (const item of items) {
          const marker = leaflet.circleMarker([item.coordinates.latitude, item.coordinates.longitude],
            { radius: 8, color: "white", weight: 2, fillColor: "#126a60", fillOpacity: 1 }).addTo(map);
          const label = document.createElement("span");
          label.textContent = item.name;
          marker.bindTooltip(label);
          marker.on("click", () => listingCallback.current?.(item));
        }
        if (items.length > 1) map.fitBounds(items.map(({coordinates}) => [coordinates.latitude, coordinates.longitude]), {padding: [30, 30], maxZoom: 14});
        if (pin) leaflet.circleMarker([pin.latitude, pin.longitude], {radius: 8, fillOpacity: .9}).addTo(map);
        if (picking) map.on("click", ({latlng}) => pinCallback.current?.({latitude: latlng.lat, longitude: latlng.lng}));
        const observer = new ResizeObserver(() => map.invalidateSize());
        observer.observe(node);
        dispose = () => { observer.disconnect(); map.remove(); };
      }).catch(() => { if (alive) setFailed(true); });
    }
    return () => { alive = false; dispose?.(); };
  }, [items, mode, pin, picking, onGoogleStatus]);

  if (mode === "google" && !googleKey) return <Status tone="info" message="The map is unavailable here. You can still browse the list and open a provider in Google Maps." />;
  return <div className="map-container">
    <div ref={box} className="map-canvas" aria-label={picking ? "Map to select a search location" : "Map of provider locations"} role="region" />
    {failed && <Status tone="info" message={picking ? "Map tiles did not load. Try entering a city or using your location." : "The map did not load. The provider list is still available."} />}
  </div>;
}
