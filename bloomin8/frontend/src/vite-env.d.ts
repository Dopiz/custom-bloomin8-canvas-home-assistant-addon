/// <reference types="vite/client" />

interface Window {
  /** Base path prefix injected by the backend for Home Assistant ingress
   * (e.g. "/api/hassio_ingress/<token>"). Empty string when served at root /
   * in local dev. All API + image URLs are built relative to this. */
  __BASE__?: string;
}
