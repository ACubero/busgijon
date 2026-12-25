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
