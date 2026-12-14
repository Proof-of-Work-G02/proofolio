import { createServer } from "node:http";
import { RENDER_TIMEOUT_MS } from "./config";
import { createRequestListener } from "./http";
import { log } from "./log";

const port = Number(process.env.PORT ?? 8080);
const server = createServer(createRequestListener(process.env.INTERNAL_SERVICE_SECRET ?? ""));
server.requestTimeout = RENDER_TIMEOUT_MS;
server.headersTimeout = RENDER_TIMEOUT_MS;

server.listen(port, () => {
  log("INFO", "server.started", `Render worker listening on port ${port}.`, { port });
});

for (const signal of ["SIGINT", "SIGTERM"] as const) {
  process.on(signal, () => server.close(() => process.exit(0)));
}
