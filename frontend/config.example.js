/**
 * Example production overrides for C-Mitra frontend.
 * Copy values into config.js (or inject window.__CMITRA_CONFIG__ before app.js)
 * when an authorized HTTPS backend is available.
 *
 * Do not commit real internal hostnames that are not approved for public use.
 */
window.__CMITRA_CONFIG__ = {
  // Public HTTPS origin that reverse-proxies Rasa REST webhook only, e.g.:
  // "https://cmitra-api.example.gov.in"
  botBaseUrl: "",
  // Public HTTPS origin that reverse-proxies document gateway /documents and /revoke only, e.g.:
  // "https://cmitra-docs.example.gov.in"
  documentGatewayBase: "",
};
