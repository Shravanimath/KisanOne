/**
 * KisanOne frontend runtime configuration.
 *
 * Production deployments set window.KISANONE_API_BASE_URL (or update API_BASE_URL below)
 * to the deployed API Gateway HTTP API URL. When empty (""), requests use the current origin.
 */
window.KISANONE_CONFIG = {
  API_BASE_URL: window.KISANONE_API_BASE_URL || "",
  DEFAULT_MAP_CENTER: [22.5937, 78.9629],
  DEFAULT_MAP_ZOOM: 5,
};
