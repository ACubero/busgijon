# Bus Gijón

PWA de llegadas de autobús en tiempo real para la red EMTUSA (Gijón, Asturias).

![Bus Gijón](screenshots/README.png)

## Funcionalidades

- **Llegadas en tiempo real** — consulta los próximos autobuses de cualquier parada
- **Mapa interactivo** — visualiza paradas cercanas con Leaflet, tema oscuro/claro
- **Geolocalización** — filtra paradas por proximidad y muestra la distancia
- **Favoritos** — guarda tus paradas habituales
- **Recorridos** — dibuja cada línea sobre las calles, por sentido y tipo de día
- **Alertas push** — avisa cuando tu bus está a los minutos que elijas; caducan a los 60 min
- **Transbordo y horarios** — en «Más»: calcula el enlace entre dos paradas y las próximas salidas de una línea
- **Asistente IA** — chat con acciones rápidas (Anthropic, OpenAI, Deepseek, Gemini)
- **Refresco automático** — cuenta atrás configurable (30s – 30min), pausable
- **PWA instalable** — funciona como app nativa en móvil y escritorio
- **Accesible** — slider de tamaño de fuente (16–22px), alto contraste exterior

## Stack

| Capa | Tecnología |
|------|-----------|
| Frontend | Vanilla JS (ES modules), Vite 7 |
| Mapa | Leaflet 1.9 |
| Backend | FastAPI, SQLite, Web Push |
| Datos | EMTUSA REST + OAuth2, OSRM |
| PWA | Service Worker, Web App Manifest |
| IA | Anthropic / OpenAI / Deepseek / Gemini (configurable) |

## Inicio rápido

Necesitas Python 3.12+ con [uv](https://docs.astral.sh/uv/) y Node.js 22.12+ o 24.

**1. Backend** (guarda las credenciales y hace de proxy de EMTUSA):

```bash
git clone https://github.com/ACubero/busgijon.git
cd busgijon/backend
cp .env.example .env        # rellena las credenciales EMTUSA y las claves VAPID
uv sync --extra dev
uv run uvicorn app.main:app --port 8000
```

**2. Frontend**, en otra terminal:

```bash
cd busgijon/webapp
npm install
npm run dev                 # redirige /api al backend del puerto 8000
```

El frontend no lleva credenciales: Vite incrusta las variables `VITE_*` que usa el código en el JavaScript público.

### Pruebas

```bash
cd backend && uv run --extra dev pytest
cd webapp && npm test
```

### Producción

`npm run build` genera `webapp/dist/`. La app espera publicarse en `/apps/busgijon/`, con el backend en `/apps/busgijon/api/` (se cambia en `src/api.js` y `src/alert.js`). Las notificaciones push requieren HTTPS.

## Estructura

```
backend/app/
├── main.py            # FastAPI: arranque y tareas de fondo
├── emtusa_client.py   # Cliente EMTUSA — OAuth2, rutas permitidas
├── route_shapes.py    # Recorridos ajustados a calles (OSRM)
├── poller.py          # Vigila las alertas y envía los avisos push
├── ownership.py       # Cada dispositivo solo ve sus alertas
└── routers/           # proxy, alerts, push, routes
webapp/
├── src/
│   ├── main.js        # Estado global, orquestación, init()
│   ├── api.js         # Peticiones al backend
│   ├── map.js         # Mapa Leaflet — marcadores, temas
│   ├── routes.js      # Selector de recorridos
│   ├── geo.js         # Geolocalización, filtrado por distancia
│   ├── ui.js          # Renderizado DOM, escapado de textos
│   ├── alert.js       # Suscripción push y alertas
│   ├── ai.js          # Asistente IA
│   └── style.css      # Tema oscuro/claro (CSS variables)
└── public/sw.js       # Service Worker: caché y notificaciones
```

## Credenciales EMTUSA

Necesitas una cuenta de acceso a la API REST de EMTUSA. Contacta con el Ayuntamiento de Gijón o consulta el portal de datos abiertos del municipio.

## Licencia

MIT — ver [LICENSE](LICENSE)
