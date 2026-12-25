// @vitest-environment happy-dom
import { beforeEach, describe, expect, it } from "vitest";
import * as ui from "../src/ui.js";

const EVIL = `<img src=x onerror="alert(1)">`;
const arrival = (extra = {}) => ({
  lineId: "1", direction: "Centro", stopName: "Uria", stopId: "46", minutes: 3, userDistance: 120, ...extra,
});

beforeEach(() => {
  document.body.innerHTML = `
    <div id="arrivals-container"></div><div id="alerts-list"></div>
    <div id="filter-chip-container"></div><div id="results"></div>`;
});

describe("textos externos escapados", () => {
  const evilArrival = arrival({ lineId: EVIL, direction: EVIL, stopName: EVIL, stopId: EVIL, lineColor: "#112233" });
  const cases = {
    "lista de llegadas": () => ui.renderArrivals([[evilArrival]], () => {}),
    "grupo de paradas": () => ui.renderArrivals([[evilArrival, evilArrival]], () => {}),
    "lista de alertas": () => ui.renderAlertsList(
      [{ id: 1, lineId: EVIL, lineName: EVIL, direction: EVIL, stopId: EVIL, stopName: EVIL, thresholdMinutes: 5 }], () => {}),
    "diálogo de alerta": () => ui.showAlertDialog(evilArrival, () => {}),
    "filtro por parada": () => ui.showFilterChip(EVIL, EVIL, () => {}),
    "buscador de transbordo": () => ui.renderTransferResults([{ idparada: EVIL, descripcion: EVIL }], "results", () => {}),
    "panel de transbordo": () => ui.renderTransferDashboard([evilArrival], [evilArrival],
      { stop1: { descripcion: EVIL }, stop2: { descripcion: EVIL }, departureTime: EVIL }, () => {}),
  };
  it.each(Object.entries(cases))("%s", (_, render) => {
    render();
    expect(document.querySelector("img")).toBeNull();
    expect(document.body.textContent).toContain("<img");
  });
});
