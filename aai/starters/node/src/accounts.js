// Sign-in: passwords as salted scrypt hashes, sessions as random tokens of which only a hash is stored.
import { createHash, randomBytes, scryptSync, timingSafeEqual } from "node:crypto";

export const PERMISSIONS = { editor: ["items.view", "items.edit"], viewer: ["items.view"] };
const MINUTES = 30;
const hashToken = (token) => createHash("sha256").update(token).digest("hex");
const scrypt = (password, salt) => scryptSync(password, salt, 32, { N: 32768, r: 8, p: 1, maxmem: 64 * 1024 * 1024 });
const NOBODY = `${"00".repeat(16)}:${"00".repeat(32)}`; // checked for unknown names, so they take as long as known ones

export const accounts = (db) => ({
  create(username, password, role) {
    if (password.length < 8) throw new Error("The password is too short");
    const salt = randomBytes(16);
    db.prepare("INSERT OR IGNORE INTO users (username, role, password_hash) VALUES (?, ?, ?)").run(username, role, `${salt.toString("hex")}:${scrypt(password, salt).toString("hex")}`);
  },
  signIn(username, password) {
    const user = db.prepare("SELECT * FROM users WHERE username=?").get(String(username ?? ""));
    const [salt, hash] = (user ? user.password_hash : NOBODY).split(":").map((x) => Buffer.from(x, "hex"));
    if (!timingSafeEqual(scrypt(String(password ?? "").slice(0, 200), salt), hash) || !user) return null;
    const token = randomBytes(32).toString("base64url");
    db.prepare("DELETE FROM sessions WHERE expires_at<?").run(Date.now());
    db.prepare("INSERT INTO sessions (token_hash, username, expires_at) VALUES (?, ?, ?)").run(hashToken(token), user.username, Date.now() + MINUTES * 60000);
    return { token, role: user.role };
  },
  // The person behind a token. Every request keeps the session open for another half hour.
  user(token) {
    if (!token) return null;
    const found = db.prepare("SELECT u.username, u.role FROM sessions s JOIN users u ON u.username=s.username WHERE s.token_hash=? AND s.expires_at>?").get(hashToken(token), Date.now());
    if (found) db.prepare("UPDATE sessions SET expires_at=? WHERE token_hash=?").run(Date.now() + MINUTES * 60000, hashToken(token));
    return found || null;
  },
  signOut(token) { if (token) db.prepare("DELETE FROM sessions WHERE token_hash=?").run(hashToken(token)); },
});
