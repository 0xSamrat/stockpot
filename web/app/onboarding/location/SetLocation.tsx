"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";

import { Check, Store, Truck } from "@/components/icons";
import type { KitchenLocation } from "@/lib/api";

/*
  Where the kitchen is, and how far it will travel.

  ⚠️ THE BROWSER GIVES US THE LOCATION. No map library, no geocoding service,
  no API key — one call the browser already has, and nothing is fetched from
  anywhere. Same rule as the fonts and the icons: a demo that dies because a
  map host is slow is a demo that dies for no reason.

  ⚠️ TWO DISTANCES, NOT ONE. How far you will drive to deliver, and how far
  you will accept a delivery from. They are genuinely different questions, and
  a single number would force the corner shop that will walk 500m and the
  caterer with a van to hold the same opinion.
*/

const PRESETS = [
  { m: 2_000, label: "2 km", hint: "walking distance" },
  { m: 5_000, label: "5 km", hint: "same neighbourhood" },
  { m: 15_000, label: "15 km", hint: "across town" },
  { m: 30_000, label: "30 km", hint: "the whole city" },
];

/*
  ⚠️ DECLARED OUT HERE, NOT INSIDE THE COMPONENT.

  It started life inside `SetLocation`, which rebuilds it on every render and
  therefore throws away its state on every keystroke. The linter caught it
  before a human did.
*/
function Radii({
  value,
  onChange,
  id,
}: {
  value: number;
  onChange: (m: number) => void;
  id: string;
}) {
  return (
    <div className="mt-2.5 flex flex-wrap gap-2">
      {PRESETS.map((p) => (
        <button
          key={p.m}
          type="button"
          onClick={() => onChange(p.m)}
          aria-pressed={value === p.m}
          title={p.hint}
          className={`btn btn-sm ${value === p.m ? "btn-primary" : "btn-ghost"}`}
        >
          {p.label}
        </button>
      ))}
      <label className="sr-only" htmlFor={id}>
        Or a distance of your own, in kilometres
      </label>
      <input
        id={id}
        type="number"
        min={0.1}
        max={200}
        step={0.5}
        value={(value / 1000).toString()}
        onChange={(e) => {
          const km = Number(e.target.value);
          if (km > 0) onChange(Math.round(km * 1000));
        }}
        className="field field-sm w-24 text-right font-mono"
      />
    </div>
  );
}

export default function SetLocation({ current }: { current: KitchenLocation }) {
  const router = useRouter();
  const [deliver, setDeliver] = useState(current.deliver_radius_m);
  const [accept, setAccept] = useState(current.accept_radius_m);
  const [pin, setPin] = useState<{ lat: number; lng: number } | null>(
    current.lat !== null && current.lng !== null
      ? { lat: current.lat, lng: current.lng }
      : null,
  );
  const [locating, setLocating] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<{ bad: boolean; text: string } | null>(null);

  function findMe() {
    if (!navigator.geolocation) {
      setNote({
        bad: true,
        text: "This browser will not share a location. Type the coordinates instead.",
      });
      return;
    }
    setLocating(true);
    setNote(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setPin({
          lat: Number(pos.coords.latitude.toFixed(6)),
          lng: Number(pos.coords.longitude.toFixed(6)),
        });
        setLocating(false);
      },
      (err) => {
        setLocating(false);
        setNote({
          bad: true,
          text:
            err.code === err.PERMISSION_DENIED
              ? "You said no to sharing your location — which is fine. Type it in below instead."
              : "Could not work out where you are. Type it in below instead.",
        });
      },
      { enableHighAccuracy: false, timeout: 10_000 },
    );
  }

  async function save() {
    setBusy(true);
    setNote(null);
    try {
      const res = await fetch("/api/onboarding/location", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(pin ? { lat: pin.lat, lng: pin.lng } : {}),
          deliver_radius_m: deliver,
          accept_radius_m: accept,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : `That did not save (${res.status}).`,
        );
      }
      setNote({ bad: false, text: body.detail });
      router.refresh();
    } catch (err) {
      setNote({
        bad: true,
        text: err instanceof Error ? err.message : "Something went wrong.",
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-7">
      {/* ---- where you are ---- */}
      <section>
        <h2 className="h2">Where is your kitchen?</h2>
        <p className="mt-1.5 text-sm text-dim">
          Used only to work out how far food would have to travel. It is never
          shown to other kitchens as an address — they see a distance.
        </p>

        <div className="mt-3 flex flex-wrap items-center gap-3">
          <button
            onClick={findMe}
            disabled={locating}
            className="btn btn-ghost btn-sm"
          >
            {locating ? "Finding you…" : "Use my location"}
          </button>
          {pin ? (
            <span className="chip gap-1.5 border-none bg-(--c-go-soft) text-go shadow-none">
              <Check className="h-3.5 w-3.5" />
              <span className="tabular">
                {pin.lat.toFixed(4)}, {pin.lng.toFixed(4)}
              </span>
            </span>
          ) : (
            <span className="chip gap-1.5 border-none bg-(--c-warn-soft) text-warn shadow-none">
              not set
            </span>
          )}
        </div>

        <details className="mt-3">
          <summary className="a-quiet cursor-pointer text-sm">
            Type it in instead
          </summary>
          <div className="mt-2.5 flex flex-wrap gap-2">
            <input
              aria-label="Latitude"
              placeholder="latitude"
              inputMode="decimal"
              defaultValue={pin?.lat ?? ""}
              onChange={(e) =>
                setPin((p) => ({
                  lat: Number(e.target.value),
                  lng: p?.lng ?? 0,
                }))
              }
              className="field field-sm w-36 font-mono"
            />
            <input
              aria-label="Longitude"
              placeholder="longitude"
              inputMode="decimal"
              defaultValue={pin?.lng ?? ""}
              onChange={(e) =>
                setPin((p) => ({
                  lat: p?.lat ?? 0,
                  lng: Number(e.target.value),
                }))
              }
              className="field field-sm w-36 font-mono"
            />
          </div>
        </details>
      </section>

      {/* ---- how far ---- */}
      <section className="mt-8">
        <h2 className="h2">How far will you go?</h2>
        <p className="mt-1.5 text-sm text-dim">
          Two answers, because they are two questions. The stricter of your
          limit and theirs is the one that applies.
        </p>

        <div className="surface-sunk mt-4 p-4">
          <p className="flex items-center gap-2 font-medium">
            <Truck className="h-4 w-4 text-faint" />
            To deliver, I will drive up to
          </p>
          <Radii value={deliver} onChange={setDeliver} id="deliver-km" />
        </div>

        <div className="surface-sunk mt-3 p-4">
          <p className="flex items-center gap-2 font-medium">
            <Store className="h-4 w-4 text-faint" />
            I will accept a delivery from up to
          </p>
          <Radii value={accept} onChange={setAccept} id="accept-km" />
        </div>

        <p className="mt-3 text-xs text-faint">
          Food close to its date travels less far whatever you pick here — a day
          left goes 5km, three days 15km. That only ever shortens the trip.
        </p>
      </section>

      <button onClick={save} disabled={busy} className="btn btn-accent mt-7">
        {busy ? "Saving…" : "Save"}
      </button>

      {note && (
        <p className={`note mt-4 ${note.bad ? "note-bad" : "note-ok"}`}>
          {note.text}
        </p>
      )}

      {!pin && (
        <p className="note note-warn mt-4">
          Until you set a location we cannot judge distance, so{" "}
          <strong>any kitchen can trade with you, however far away</strong>. We
          would rather say that than quietly guess.
        </p>
      )}
    </div>
  );
}
