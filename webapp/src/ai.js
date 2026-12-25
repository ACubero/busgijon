/**
 * ai.js — Asistente IA para Bus Gijón
 * Proveedores: OpenAI, Deepseek (OpenAI-compatible), Gemini, Anthropic
 */

export const DEFAULT_SYSTEM_PROMPT = `Eres un asistente de transporte EMTUSA (Gijón). REGLAS OBLIGATORIAS:
1. Usa SOLO los datos del CONTEXTO. Nunca inventes paradas, líneas, tiempos ni destinos.
2. Sé CONCISO y directo. Sin frases de introducción ("Basándome en...", "Según los datos...", etc.).
3. Al responder sobre rutas a un destino: menciona ÚNICAMENTE las líneas cuyo trayecto llega a ese destino. Ignora completamente las demás líneas.
4. Si ninguna línea del contexto llega al destino solicitado, responde solo: "No hay líneas cercanas que lleguen a ese destino."
5. Si no hay datos suficientes en el contexto, di: "No tengo datos para responder esto."
6. El usuario está en la calle. Respuestas cortas y útiles.`;

// Modelo por defecto de cada proveedor. Caducan: revisar sus páginas de
// "deprecations" de vez en cuando (última revisión: 2026-12-25).
const DEFAULT_MODELS = {
  openai:    'gpt-6-luna',
  deepseek:  'deepseek-flash',
  gemini:    'gemini-3.6-flash',
  anthropic: 'claude-haiku-5-5',
};

// Incluye el razonamiento interno del modelo, no solo la respuesta visible
const MAX_TOKENS = 4096;

const LS = 'bus_ai_';

export function getAIConfig() {
  return {
    provider:     localStorage.getItem(LS + 'provider')       || '',
    apiKey:       localStorage.getItem(LS + 'api_key')        || '',
    model:        localStorage.getItem(LS + 'model')          || '',
    systemPrompt: localStorage.getItem(LS + 'system_prompt')  || DEFAULT_SYSTEM_PROMPT,
  };
}

export function saveAIConfig(config) {
  localStorage.setItem(LS + 'provider',      config.provider      || '');
  localStorage.setItem(LS + 'api_key',       config.apiKey        || '');
  localStorage.setItem(LS + 'model',         config.model         || '');
  localStorage.setItem(LS + 'system_prompt', config.systemPrompt  || DEFAULT_SYSTEM_PROMPT);
}

export function buildContext(state) {
  return {
    fecha_hora: new Date().toLocaleString('es-ES'),
    ubicacion: state.userLocation
      ? { lat: +state.userLocation.lat.toFixed(5), lng: +state.userLocation.lng.toFixed(5) }
      : null,
    paradas_cercanas: state.nearbyStops.slice(0, 8).map(s => ({
      id: s.idparada,
      nombre: s.descripcion,
      distancia_metros: s.distance ? Math.round(s.distance) : null,
      lineas: [...new Set(state.allArrivals.filter(a => a.stopId == s.idparada).map(a => a.lineId))],
    })),
    llegadas_actuales: state.allArrivals.slice(0, 30).map(a => ({
      linea: a.lineId,
      destino_trayecto: a.direction,
      parada: a.stopName,
      distancia_parada_metros: a.userDistance ? Math.round(a.userDistance) : null,
      minutos: a.busAtStop ? 0 : a.minutes,
      en_parada: a.busAtStop,
    })),
    // Recorridos completos de líneas cercanas (paradas por trayecto)
    recorridos_lineas: Object.entries(state.linesDetailMap || {}).map(([code, d]) => ({
      linea: code,
      nombre: state.linesMap[code]?.name || '',
      trayectos: d.trayectos.map(t => ({
        destino: t.destino,
        paradas: t.paradas,
      })),
    })),
    radio_busqueda_metros: state.radiusMeters,
  };
}

// history = [{role:'user'|'assistant', content: string}, ...]  (máx últimos 10 intercambios)
export async function askAI(question, context, config, history = []) {
  if (!config.provider) throw new Error('Configura el proveedor en Ajustes → IA');
  if (!config.apiKey)   throw new Error('Configura la clave API en Ajustes → IA');

  const systemPrompt = (config.systemPrompt || DEFAULT_SYSTEM_PROMPT)
    + '\n\nCONTEXTO EN TIEMPO REAL:\n' + JSON.stringify(context, null, 2);

  const ask = { openai: _askOpenAI, deepseek: _askOpenAI, gemini: _askGemini, anthropic: _askAnthropic }[config.provider];
  if (!ask) throw new Error('Proveedor desconocido: ' + config.provider);

  const recentHistory = history.slice(-20); // últimos 10 intercambios (20 mensajes)
  const model  = config.model || DEFAULT_MODELS[config.provider];
  const answer = (await ask(question, systemPrompt, { ...config, model }, recentHistory))?.trim();
  if (!answer) throw new Error('El modelo no ha devuelto respuesta. Prueba otra pregunta u otro modelo en Ajustes → IA');
  return answer;
}

async function _postJSON(url, headers, body) {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...headers },
    body: JSON.stringify(body),
  });
  if (!res.ok) { const e = await res.json().catch(() => ({})); throw new Error(e.error?.message || `Error ${res.status}`); }
  return res.json();
}

async function _askOpenAI(question, systemPrompt, config, history) {
  const deepseek = config.provider === 'deepseek';
  const base = deepseek ? 'https://api.deepseek.com/v1' : 'https://api.openai.com/v1';

  const data = await _postJSON(`${base}/chat/completions`, { 'Authorization': `Bearer ${config.apiKey}` }, {
    model: config.model,
    messages: [
      { role: 'system', content: systemPrompt },
      ...history,
      { role: 'user', content: question },
    ],
    [deepseek ? 'max_tokens' : 'max_completion_tokens']: MAX_TOKENS,
  });
  return data.choices?.[0]?.message?.content;
}

async function _askGemini(question, systemPrompt, config, history) {
  const url = `https://generativelanguage.googleapis.com/v1beta/models/${config.model}:generateContent?key=${config.apiKey}`;

  const contents = [
    ...history.map(m => ({ role: m.role === 'assistant' ? 'model' : 'user', parts: [{ text: m.content }] })),
    { role: 'user', parts: [{ text: question }] },
  ];

  const data = await _postJSON(url, {}, {
    system_instruction: { parts: [{ text: systemPrompt }] },
    contents,
    generationConfig: { maxOutputTokens: MAX_TOKENS },
  });
  const parts = data.candidates?.[0]?.content?.parts ?? [];
  return parts.filter(p => p.text && !p.thought).map(p => p.text).join('');
}

async function _askAnthropic(question, systemPrompt, config, history) {
  const data = await _postJSON('https://api.anthropic.com/v1/messages', {
    'x-api-key': config.apiKey,
    'anthropic-version': '2023-06-01',
    'anthropic-dangerous-direct-browser-access': 'true',
  }, {
    model: config.model,
    max_tokens: MAX_TOKENS,
    system: systemPrompt,
    messages: [...history, { role: 'user', content: question }],
  });
  return (data.content ?? []).filter(b => b.type === 'text').map(b => b.text).join('');
}

export function startVoiceRecognition(onResult, onError) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) { onError('Reconocimiento de voz no disponible en este navegador'); return null; }

  const r = new SR();
  r.lang = 'es-ES';
  r.continuous = false;
  r.interimResults = false;
  r.onresult = e => onResult(e.results[0][0].transcript);
  r.onerror  = e => onError(e.error === 'not-allowed' ? 'Permiso de micrófono denegado' : `Error de voz: ${e.error}`);
  r.start();
  return r;
}
