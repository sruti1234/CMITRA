/**
 * Example production overrides for C-Mitra frontend.
 * Copy values into config.js (or inject window.__CMITRA_CONFIG__ before app.js)
 * when an authorized HTTPS backend is available.
 *
 * Render: set BOTH bases to the same Web Service HTTPS origin (nginx routes
 * /webhooks/rest/webhook and /documents|/revoke on one host), e.g.:
 *   botBaseUrl: "https://cmitra-backend.onrender.com"
 *   documentGatewayBase: "https://cmitra-backend.onrender.com"
 *
 * Do not invent a backend URL. Leave empty until the Render service exists.
 */
window.__CMITRA_CONFIG__ = {
  botBaseUrl: "",
  documentGatewayBase: "",
};
