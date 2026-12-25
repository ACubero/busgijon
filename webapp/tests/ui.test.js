// @vitest-environment happy-dom
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as ui from "../src/ui.js";

const arrival = (extra = {}) => ({
  lineId: "1", direction: "Centro", stopName: "Uria", stopId: "46", minutes: 3, userDistance: 120, ...extra,
});

beforeEach(() => {
  document.body.innerHTML = '<div id="arrivals-container"></div>';
});

describe("renderArrivals", () => {
  it("abre el mapa al pulsar cualquier parada, también en líneas agrupadas", () => {
    const onRowClick = vi.fn();
    const [a, b, c] = [arrival(), arrival({ stopId: "47" }), arrival({ lineId: "2", stopId: "48" })];
    ui.renderArrivals([[a, b], [c]], onRowClick);
    const names = document.querySelectorAll(".arrival-stop-name");
    names[1].click();
    names[2].click();
    expect(onRowClick.mock.calls).toEqual([[b], [c]]);
  });

  it("favorito y alerta no abren el mapa", () => {
    const onRowClick = vi.fn(), onToggleFav = vi.fn(), onCreateAlert = vi.fn();
    const group = [arrival(), arrival({ stopId: "47" })];
    ui.renderArrivals([group], onRowClick, { onToggleFav, onCreateAlert });
    document.querySelectorAll(".fav-btn")[1].click();
    document.querySelectorAll(".alert-btn")[1].click();
    expect(onRowClick).not.toHaveBeenCalled();
    expect(onToggleFav).toHaveBeenCalledWith("47");
    expect(onCreateAlert).toHaveBeenCalledWith(group[1]);
  });
});
