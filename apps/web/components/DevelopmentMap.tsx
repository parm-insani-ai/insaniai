"use client";

import "leaflet/dist/leaflet.css";
import { useEffect, useRef } from "react";
import type { Development } from "@/lib/types";
import { money } from "./ui";

const HALIFAX: [number, number] = [44.67, -63.6];

function escapeHtml(s: string) {
  return s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

/** Marker size grows with project value; colour marks permit stage. */
export function DevelopmentMap({ items, onSelect }: { items: Development[]; onSelect: (d: Development) => void }) {
  const el = useRef<HTMLDivElement>(null);
  const select = useRef(onSelect);
  select.current = onSelect;

  useEffect(() => {
    let map: import("leaflet").Map | undefined;
    let cancelled = false;
    void import("leaflet").then((L) => {
      if (cancelled || !el.current) return;
      map = L.map(el.current).setView(HALIFAX, 11);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      }).addTo(map);
      const points: [number, number][] = [];
      for (const d of items) {
        if (d.latitude == null || d.longitude == null) continue;
        const at: [number, number] = [Number(d.latitude), Number(d.longitude)];
        points.push(at);
        const value = Number(d.estimated_project_value_high ?? 0);
        const radius = Math.max(5, Math.min(22, Math.log10(Math.max(value, 1e5)) * 4 - 17));
        L.circleMarker(at, {
          radius,
          color: d.status === "permitted" ? "#0f5f4c" : "#8a5a00",
          weight: 1.5,
          fillOpacity: 0.35,
        })
          .bindTooltip(
            `<strong>${escapeHtml(d.name)}</strong><br>${money(d.estimated_project_value_high) ?? "Value unknown"} · ${escapeHtml(d.status.replace(/_/g, " "))}`,
          )
          .on("click", () => select.current(d))
          .addTo(map);
      }
      if (points.length) map.fitBounds(L.latLngBounds(points).pad(0.05));
    });
    return () => {
      cancelled = true;
      map?.remove();
    };
  }, [items]);

  return (
    <div>
      <div ref={el} className="h-[560px] w-full rounded-lg border border-line" data-testid="map" />
      <p className="mt-2 text-xs text-ink-faint">
        Green: permit issued. Amber: application in progress. Larger circles are higher declared project values.
      </p>
    </div>
  );
}
