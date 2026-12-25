import { beforeEach, expect, it, vi } from "vitest";

let api;
let calls;

beforeEach(async () => {
  vi.resetModules();
  calls = [];
  vi.stubGlobal("fetch", async (url, opts = {}) => {
    calls.push({ url, ...opts });
    const body = url.endsWith("vapid-public")
      ? { publicKey: "AAAA" }
      : url.endsWith("push/subscribe")
        ? { id: 7, token: "secreto" }
        : [];
    return { ok: true, status: 200, json: async () => body };
  });
  vi.stubGlobal("window", { PushManager: class {} });
  vi.stubGlobal("navigator", {
    serviceWorker: {
      ready: Promise.resolve({ pushManager: { subscribe: async () => ({ toJSON: () => ({}) }) } }),
    },
  });
  api = await import("../src/alert.js");
});

it("sin suscripción no pide alertas: no hay forma de saber cuáles son propias", async () => {
  expect(await api.getActiveAlerts()).toEqual([]);
  expect(calls).toEqual([]);
});

it("tras suscribirse, identifica la suscripción en cada petición", async () => {
  await api.createAlert({ lineId: "1" });
  await api.getActiveAlerts();
  await api.deleteAlert(3);
  const [create, list, del] = calls.slice(-3);
  expect(JSON.parse(create.body).subscriptionId).toBe(7);
  expect(list.url).toContain("subscriptionId=7");
  expect(del.url).toContain("alerts/3?subscriptionId=7");
  for (const c of [create, list, del]) expect(c.headers["X-Subscription-Token"]).toBe("secreto");
});
