// The database, with the changes in db/*.sql applied once and in order.
import { mkdirSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

export const ROOT = path.resolve(import.meta.dirname, "..");

export function open(folder = process.env.APP_DATA || path.join(ROOT, "data")) {
  mkdirSync(folder, { recursive: true });
  const db = new DatabaseSync(path.join(folder, "app.db"));
  db.exec("PRAGMA busy_timeout = 15000; PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON");
  migrate(db);
  return db;
}

export function migrate(db) {
  const version = () => db.prepare("PRAGMA user_version").get().user_version;
  for (const file of readdirSync(path.join(ROOT, "db")).filter((f) => f.endsWith(".sql")).sort()) {
    const number = parseInt(file, 10);
    if (number <= version()) continue;
    transaction(db, () => {
      if (number > version()) db.exec(`${readFileSync(path.join(ROOT, "db", file), "utf8")}; PRAGMA user_version = ${number}`);
    });
  }
}

// Saves everything at the end, or nothing when an error is thrown.
export function transaction(db, work) {
  db.exec("BEGIN IMMEDIATE");
  try {
    const result = work();
    db.exec("COMMIT");
    return result;
  } catch (e) {
    db.exec("ROLLBACK");
    throw e;
  }
}
