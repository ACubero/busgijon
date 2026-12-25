import { describe, expect, it, vi } from "vitest";
import { getDistance, getNearbyStops, getUserLocation, GIJON_CENTER } from "../src/geo.js";

const stop = (idparada, latitud, longitud) => ({ idparada, latitud: String(latitud), longitud: String(longitud) });

describe("getDistance", () => {
  it("mide un grado de latitud (~111 km)", () => {
    expect(getDistance(43, -5, 44, -5)).toBeCloseTo(111195, -2);
  });
});

describe("getNearbyStops", () => {
  const stops = [stop(1, 43.54, -5.66), stop(2, 43.531, -5.66), stop(3, 43.5301, -5.66)];

  it("ordena por cercanía, respeta el radio y el máximo", () => {
    const ids = (max, radius) => getNearbyStops(stops, 43.53, -5.66, max, radius).map((s) => s.idparada);
    expect(ids(10, 500)).toEqual([3, 2]);
    expect(ids(1, 5000)).toEqual([3]);
  });

  it("descarta paradas sin coordenadas válidas", () => {
    expect(getNearbyStops([stop(9, "", "")], 43.53, -5.66, 10, 5000)).toEqual([]);
  });
});

describe("getUserLocation sin señal GPS", () => {
  const noSignal = { geolocation: { getCurrentPosition: (_, fail) => fail(new Error("timeout")) } };

  it("al arrancar usa el centro de Gijón", async () => {
    vi.stubGlobal("navigator", noSignal);
    await expect(getUserLocation()).resolves.toEqual(GIJON_CENTER);
  });

  it("en modo estricto falla, para conservar la última ubicación conocida", async () => {
    vi.stubGlobal("navigator", noSignal);
    await expect(getUserLocation({ strict: true })).rejects.toThrow("timeout");
    vi.stubGlobal("navigator", {});
    await expect(getUserLocation({ strict: true })).rejects.toThrow();
  });
});
