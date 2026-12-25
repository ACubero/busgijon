import { beforeEach, describe, expect, it, vi } from "vitest";
import { askAI } from "../src/ai.js";

let sent;
let reply;
const ask = (provider, model = "") => askAI("¿Qué bus?", {}, { provider, apiKey: "k", model });

beforeEach(() => {
  vi.stubGlobal("fetch", async (url, opts) => {
    sent = { url, body: JSON.parse(opts.body) };
    return { ok: true, status: 200, json: async () => reply };
  });
});

const openai = (content) => ({ choices: [{ message: { content } }] });

describe("respuestas", () => {
  it("Anthropic: ignora los bloques de razonamiento", async () => {
    reply = { content: [{ type: "thinking", thinking: "..." }, { type: "text", text: " La línea 1 " }] };
    expect(await ask("anthropic")).toBe("La línea 1");
  });

  it("Gemini: une las partes de texto e ignora el razonamiento", async () => {
    reply = { candidates: [{ content: { parts: [{ text: "pienso", thought: true }, { text: "La " }, { text: "línea 1" }] } }] };
    expect(await ask("gemini")).toBe("La línea 1");
  });

  it.each([
    ["openai", openai("")],
    ["deepseek", openai(null)],
    ["gemini", { candidates: [{ finishReason: "MAX_TOKENS" }] }],
    ["gemini", { promptFeedback: { blockReason: "SAFETY" } }],
    ["anthropic", { content: [] }],
  ])("%s: una respuesta vacía da un error comprensible", async (provider, body) => {
    reply = body;
    await expect(ask(provider)).rejects.toThrow("no ha devuelto respuesta");
  });
});

describe("peticiones", () => {
  it("cada proveedor recibe el límite de tokens con su nombre", async () => {
    reply = openai("ok");
    await ask("openai");
    expect(sent.body).toHaveProperty("max_completion_tokens");
    expect(sent.body).not.toHaveProperty("max_tokens");
    await ask("deepseek");
    expect(sent.body).toHaveProperty("max_tokens");
    expect(sent.body).not.toHaveProperty("max_completion_tokens");
  });

  it("respeta el modelo elegido en Ajustes", async () => {
    reply = openai("ok");
    await ask("openai", "mi-modelo");
    expect(sent.body.model).toBe("mi-modelo");
  });
});
