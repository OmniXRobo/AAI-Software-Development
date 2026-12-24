// The web application. Start it with: node src/server.js (PORT chooses the port)
import { readFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { accounts, PERMISSIONS } from "./accounts.js";
import { open, ROOT } from "./database.js";
import { items, Refused } from "./items.js";

const FILES = { "/": ["index.html", "text/html"], "/app.js": ["app.js", "text/javascript"], "/style.css": ["style.css", "text/css"] };

async function readBody(req) {
  let text = "", size = 0;
  req.setEncoding("utf8");
  for await (const part of req) { size += part.length; if (size > 1_000_000) throw new Refused("The request is too large", 413); text += part; }
  try { return JSON.parse(text); } catch { return null; }
}

export function createServer(db) {
  const people = accounts(db), records = items(db);
  if (["dev", "test"].includes(process.env.APP_ENV)) { // test accounts never exist in production
    people.create("erin", "erin-test-1", "editor");
    people.create("victor", "victor-test-1", "viewer");
  }
  // Every route names the permission it needs; "" means that anyone may call it.
  const routes = {
    "GET /health": ["", () => { db.prepare("SELECT 1").get(); return [200, { status: "ok" }]; }],
    "POST /auth/login": ["", ({ body }) => {
      const s = people.signIn(body?.username, body?.password);
      return s ? [200, { access_token: s.token, role: s.role }, { "Set-Cookie": `session=${s.token}; Path=/; HttpOnly; SameSite=Strict` }] : [401, { error: "Wrong username or password" }];
    }],
    "POST /auth/logout": ["", ({ token }) => { people.signOut(token); return [200, { ok: true }, { "Set-Cookie": "session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0" }]; }],
    "GET /api/me": ["items.view", ({ user }) => [200, { ...user, can_edit: PERMISSIONS[user.role].includes("items.edit") }]],
    "GET /api/items": ["items.view", ({ url }) => [200, records.search(url.searchParams.get("q") || "")]],
    "POST /api/items": ["items.edit", ({ body }) => [201, records.save(body)]],
    "PUT /api/items/{id}": ["items.edit", ({ body, id }) => [200, records.save(body, id)]],
    "DELETE /api/items/{id}": ["items.edit", ({ id }) => { records.remove(id); return [204, null]; }],
  };
  return http.createServer(async (req, res) => {
    let status, data, headers = {};
    res.setHeader("Content-Security-Policy", "default-src 'self'; img-src 'self' data:");
    res.setHeader("X-Content-Type-Options", "nosniff");
    try {
      const url = new URL(req.url, "http://localhost");
      if (req.method === "GET" && Object.hasOwn(FILES, url.pathname)) {
        const [file, type] = FILES[url.pathname];
        res.writeHead(200, { "Content-Type": `${type}; charset=utf-8` });
        res.end(await readFile(path.join(ROOT, "web", file)));
        return;
      }
      const id = /^\/api\/items\/(\d{1,15})$/.exec(url.pathname)?.[1];
      const name = `${req.method} ${id ? "/api/items/{id}" : url.pathname}`;
      if (!Object.hasOwn(routes, name)) throw new Refused("There is no such page", 404);
      const [permission, work] = routes[name];
      const token = /^Bearer (\S+)$/i.exec(req.headers.authorization || "")?.[1] || /(?:^|;\s*)session=([^;]+)/.exec(req.headers.cookie || "")?.[1];
      const user = people.user(token);
      if (permission && !user) throw new Refused("Sign in first", 401);
      if (permission && !PERMISSIONS[user.role]?.includes(permission)) throw new Refused("Your role does not allow this", 403);
      const body = ["POST", "PUT"].includes(req.method) ? await readBody(req) : null;
      [status, data, headers = {}] = work({ url, body, token, user, id: id && Number(id) });
    } catch (e) {
      if (!(e instanceof Refused)) console.error(e); // the details stay on the server
      [status, data] = e instanceof Refused ? [e.status, { error: e.message }] : [500, { error: "Something went wrong" }];
    }
    res.writeHead(status, { ...headers, ...(data === null ? {} : { "Content-Type": "application/json; charset=utf-8" }) });
    res.end(data === null ? undefined : JSON.stringify(data));
  });
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const port = Number(process.env.PORT || 3000), host = process.env.HOST || "127.0.0.1";
  createServer(open()).listen(port, host, () => console.log(`Ready on http://${host}:${port}`));
}
