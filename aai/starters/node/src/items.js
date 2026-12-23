// Items: the example to copy for each kind of record. Rules live here, away from HTTP, so tests can call them.
export class Refused extends Error {
  constructor(message, status = 400) { super(message); this.status = status; }
}

function clean(data) {
  const read = (key) => (data && ["string", "number"].includes(typeof data[key]) ? String(data[key]).trim() : "");
  const [code, name, status] = [read("code"), read("name"), read("status") || "active"];
  if (code.length < 1 || code.length > 20) throw new Refused("The code must have 1 to 20 characters");
  if (name.length < 1 || name.length > 100) throw new Refused("The name must have 1 to 100 characters");
  if (!["active", "inactive"].includes(status)) throw new Refused("The status must be active or inactive");
  return [code, name, status];
}

export const items = (db) => ({
  search(text = "") {
    const like = `%${text.replace(/[\\%_]/g, "\\$&")}%`;
    return db.prepare("SELECT * FROM items WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code LIMIT 200").all(like, like);
  },
  save(data, id = null) {
    const values = [...clean(data), new Date().toISOString()];
    try {
      if (id === null) id = db.prepare("INSERT INTO items (code, name, status, updated_at) VALUES (?, ?, ?, ?)").run(...values).lastInsertRowid;
      else if (!db.prepare("UPDATE items SET code=?, name=?, status=?, updated_at=? WHERE id=?").run(...values, id).changes) throw new Refused("There is no such item", 404);
    } catch (e) {
      if (/UNIQUE constraint/.test(e.message)) throw new Refused("This code is already used", 409);
      throw e;
    }
    return db.prepare("SELECT * FROM items WHERE id=?").get(id);
  },
  remove(id) {
    if (!db.prepare("DELETE FROM items WHERE id=?").run(id).changes) throw new Refused("There is no such item", 404);
  },
});
