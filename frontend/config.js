/**
 * C-Mitra frontend runtime configuration.
 *
 * Local development: leave bot/document bases empty — app.js uses
 * http://<hostname>:5005 and :5056 automatically.
 *
 * Deployed (e.g. Vercel): set HTTPS public API bases for the authorized
 * backend reverse proxy. Do not invent a backend URL; leave empty until
 * the departmental host is provided (UI stays disconnected).
 *
 * Operators may also override at runtime before app.js loads:
 *   window.__CMITRA_CONFIG__ = { botBaseUrl: "...", documentGatewayBase: "..." };
 */
window.__CMITRA_CONFIG__ = Object.assign(
  {
    botBaseUrl: "",
    documentGatewayBase: "",
  },
  window.__CMITRA_CONFIG__ || {}
);
