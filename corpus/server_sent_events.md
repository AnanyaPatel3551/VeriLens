# Server-Sent Events (SSE) Protocol Overview
Publisher: web-standards-notes

Server-Sent Events (SSE) allow a server to push real-time UTF-8 text updates
over a single long-lived HTTP connection using the `text/event-stream` media type.

- SSE is unidirectional (server to client), unlike full-duplex WebSockets.
- Clients reconnect automatically via the `EventSource` API or fetch streaming readers.
- Each event can include an `id:` field, allowing clients to resume cleanly via `Last-Event-ID`.
- SSE works smoothly over standard HTTP/1.1 and HTTP/2 proxies when buffering is disabled.
