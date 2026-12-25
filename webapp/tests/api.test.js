import { beforeEach, expect, it, vi } from "vitest";

let api;
let respond;
const urls = [];

beforeEach(async () => {
  vi.resetModules();
  urls.length = 0;
  vi.stubGlobal("fetch", async (url) => {
    urls.push(url);
    const { status = 200, body = {} } = respond(url);
    return { ok: status < 400, status, json: async () => body };
  });
  api = await import("../src/api.js");
});

it("un fallo puntual no deja la app sin servicio", async () => {
  respond = () => ({ status: 502 });
  await expect(api.getStopDetail(1)).rejects.toThrow("502");
  respond = () => ({ body: { idparada: 2 } });
  await expect(api.getStopDetail(2)).resolves.toEqual({ idparada: 2 });
});

it("solo habla con el backend, nunca con EMTUSA directamente", async () => {
  respond = () => ({ status: 503 });
  await api.getStopDetail(1).catch(() => {});
  expect(urls).toEqual(["/api/emtusa/paradas/parada/1"]);
});

const llegada = (codigo, destino, minutos, idtrayecto) => ({
  linea: { codigo, descripcion: `Línea ${codigo}` }, trayecto: { destino, idtrayecto }, minutos,
});
const bus = (codigo, idtrayecto) => ({
  linea: { codigo }, trayecto: { idtrayecto }, latitud: "43.531", longitud: "-5.66", idautobus: 9,
});
const grouped = (llegadas, busPositions) => {
  respond = () => ({ body: { idparada: 46, descripcion: "Uria", llegadas } });
  return api.getStopArrivalsGrouped(46, { busPositions, stopCoords: { lat: 43.53, lng: -5.66 } });
};

it("ordena las líneas por número aunque haya líneas con letra", async () => {
  const { groups } = await grouped(["10", "B1", "2", "1"].map((c) => llegada(c, "X", 5, 1)));
  expect(groups.map((g) => g.line)).toEqual(["1", "2", "10", "B1"]);
});

it("añade buses por GPS solo si coincide el trayecto real", async () => {
  const conId = await grouped([llegada("1", "Centro", 5, 3)], [bus("1", 3), bus("1", 4)]);
  expect(conId.groups[0].arrivals.map((a) => a.real)).toEqual([true, false]);
  // Sin idtrayecto no se puede cruzar: el 0 es la posición del grupo, no un trayecto
  const sinId = await grouped([llegada("1", "Centro", 5)], [bus("1", 0)]);
  expect(sinId.groups[0].arrivals.map((a) => a.real)).toEqual([true]);
});

it.each([
  ["2", "2"], ["L2", "2"], ["línea 12", "12"], ["la 12", "12"], ["la línea 4", "4"], ["linea b1", "B1"], ["Llegadas de la 20", "20"],
])("reconoce la línea en «%s»", (text, code) => {
  expect(api.parseLineCode(text)).toBe(code);
});
