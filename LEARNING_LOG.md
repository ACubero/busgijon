# Bitácora de aprendizaje

## [2026-12-25] Auditoría del repo y sus skills

### 🎯 Objetivo

Revisar todo el proyecto, corregir los errores encontrados y dejar un commit por corrección. El detalle de cada una está en su mensaje de commit.

### 🧠 Razonamiento

- **Proxy con lista blanca.** `httpx` ignora `base_url` si recibe una URL absoluta, así que el proxy enviaba el token de EMTUSA a cualquier servidor. Se acepta solo lo que encaja con las rutas conocidas; bloquear casos concretos siempre deja huecos.
- **Sin credenciales en el frontend.** Todo lo que Vite compila es público. Se eliminó el acceso directo a EMTUSA en vez de ocultarlo mejor.
- **Propiedad de las alertas con HMAC.** Los ids correlativos se adivinan. Un token derivado del endpoint push demuestra que el dispositivo es el dueño sin crear usuarios ni cambiar la base de datos.
- **Tiempo real nunca en caché.** Un «3 min» guardado hace una hora parece actual. Es preferible un aviso de error.
- **Resultados incompletos con caducidad corta.** Un fallo de un servicio externo no debe guardarse tanto como un acierto: 3 h en lugar de 7 días.
- **Colores por tema.** El verde y el amarillo del modo oscuro tenían un contraste inferior a 2:1 sobre blanco. El modo claro usa sus propios tonos.

### 📚 Conceptos Clave

- **SSRF:** conseguir que un servidor haga peticiones a donde quiera el atacante, con los permisos del servidor.
- **XSS:** texto ajeno que el navegador ejecuta como código. Se evita escapando al insertar HTML (`safeText`).
- **HMAC:** firma calculada con una clave secreta; se puede comprobar, pero no falsificar sin la clave.
- **Respuesta obsoleta (race condition):** dos peticiones pueden volver en distinto orden. Antes de pintar se comprueba que la respuesta sigue siendo la que se espera.
- **Contraste WCAG:** relación entre la luz del texto y la del fondo. El mínimo para texto normal es 4,5:1.

## [2026-12-25] Menú «Más» y caducidad de alertas

### 🎯 Objetivo

Hacer accesibles Transbordo y Horarios, que existían sin ningún botón, y caducar a los 60 minutos las alertas cuyo bus no llega.

### 🧠 Razonamiento

- **Una pestaña «Más» en vez de siete.** Con la letra al máximo, en un móvil de 360 px solo caben cinco nombres sin cortarse. Ajustes pasa a «Más» por ser lo que menos se toca.
- **La caducidad la aplica el servidor.** Así funciona aunque la app esté cerrada, y se dejan de hacer consultas a EMTUSA.

### 📚 Conceptos Clave

- **Variables CSS sin definir:** `var(--x)` no da error si `--x` no existe; la propiedad se ignora. Por eso los campos no tenían borde y nadie lo vio.
