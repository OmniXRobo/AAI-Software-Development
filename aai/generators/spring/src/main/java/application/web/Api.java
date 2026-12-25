package application.web;

import application.core.ApiError;
import application.core.Auth;
import application.core.Database;
import application.core.Definition;
import application.core.Files;
import application.core.Meta;
import application.core.People;
import application.core.Person;
import application.core.Records;
import com.fasterxml.jackson.core.JsonProcessingException;
import jakarta.servlet.http.Cookie;
import jakarta.servlet.http.HttpServletRequest;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.http.HttpHeaders;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseCookie;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** The addresses of the application (docs/openapi.json). It only reads the request and writes the answer; application.core does the work. */
@RestController
@RequestMapping("/api")
class Api {
    private static final String COOKIE = "app_session";
    private static final Map<String, Boolean> DONE = Map.of("done", true);

    private final Database db;
    private final Auth auth;
    private final Files files;

    Api(Database db, Auth auth, Files files) {
        this.db = db;
        this.auth = auth;
        this.files = files;
    }

    // --- the request ----------------------------------------------------------------------------------------------------------
    private static String bearer(HttpServletRequest r) {
        String h = r.getHeader("Authorization");
        return h != null && h.startsWith("Bearer ") ? h.substring(7) : null;
    }

    private static String token(HttpServletRequest r) {
        if (bearer(r) != null) return bearer(r);
        for (Cookie c : r.getCookies() == null ? new Cookie[0] : r.getCookies()) if (c.getName().equals(COOKIE)) return c.getValue();
        return "";
    }

    private Person person(HttpServletRequest r) {
        Person p = anybody(r);
        if (p.mustChange()) throw new ApiError(403, "password_change", "Change your password first.");
        return p;
    }

    private Person anybody(HttpServletRequest r) {
        Person p = auth.person(token(r));
        if (p == null) throw new ApiError(401, "session", "Sign in first.");
        // A form of a foreign page cannot send this header, so it cannot use the cookie to change something.
        if (!r.getMethod().equals("GET") && !r.getMethod().equals("HEAD") && bearer(r) == null && !"app".equals(r.getHeader("X-Requested-With"))) {
            throw new ApiError(403, "origin", "The request did not come from this application.");
        }
        return p;
    }

    private Records records(HttpServletRequest r) {
        return new Records(db, files, person(r));
    }

    private static String text(Map<String, Object> body, String name) {
        Object v = body.get(name);
        return v == null ? "" : v.toString();
    }

    private static String comment(Map<String, Object> body) {
        String c = text(body, "comment");
        return c.substring(0, Math.min(2000, c.length()));
    }

    private static long version(Map<String, Object> body) {
        return body.get("version") instanceof Number n ? n.longValue() : 0;
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> values(Map<String, Object> body) {
        if (!(body.get("values") instanceof Map)) throw new ApiError(400, "request", "The request needs values.");
        return (Map<String, Object>) body.get("values");
    }

    private static int number(String v, int other) {
        return v != null && v.matches("[0-9]{1,9}") ? Integer.parseInt(v) : other;
    }

    private static Records.Ask ask(Map<String, String> q) {
        try {
            List<?> filter = Definition.JSON.readValue(q.getOrDefault("filter", "[]"), List.class);
            if (filter.size() > 30) throw new ApiError(400, "filter", "This filter is not known.");
            return new Records.Ask(filter, q.getOrDefault("q", ""), q.getOrDefault("sort", ""), q.getOrDefault("dir", ""), number(q.get("page"), 1), number(q.get("size"), 25));
        } catch (JsonProcessingException e) {
            throw new ApiError(400, "filter", "This filter is not known.");
        }
    }

    /** Does the work once, even when the same request arrives again. */
    private ResponseEntity<String> once(HttpServletRequest r, Map<String, Object> body, Person person, int status, Supplier<Object> work) {
        String key = r.getHeader("Idempotency-Key");
        if (key == null || key.isEmpty()) return answer(status, json(work.get()));
        if (key.length() > 100) throw new ApiError(400, "idempotency", "The key is too long.");
        String digest;
        try {
            digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest((r.getMethod() + r.getRequestURI() + json(body)).getBytes(StandardCharsets.UTF_8)));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
        return db.transaction(() -> {
            if (db.run("INSERT INTO sys_requests (member, request_key, digest, at, status, answer) VALUES (?, ?, ?, ?, 0, '') ON CONFLICT DO NOTHING", person.id(), key, digest,
                    Definition.now()) == 0) {
                Map<String, Object> old = db.row("SELECT * FROM sys_requests WHERE member = ? AND request_key = ?", person.id(), key);
                if (!old.get("digest").equals(digest)) throw new ApiError(422, "idempotency", "This key belongs to another request.");
                return answer(((Number) old.get("status")).intValue(), (String) old.get("answer"));
            }
            String text = json(work.get());
            db.run("UPDATE sys_requests SET status = ?, answer = ? WHERE member = ? AND request_key = ?", status, text, person.id(), key);
            return answer(status, text);
        });
    }

    private static ResponseEntity<String> answer(int status, String text) {
        return ResponseEntity.status(status).contentType(new MediaType(MediaType.APPLICATION_JSON, StandardCharsets.UTF_8)).body(text);
    }

    private static String json(Object v) {
        try {
            return Definition.JSON.writeValueAsString(v);
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
    }

    @ExceptionHandler
    ResponseEntity<Map<String, Object>> refused(ApiError e) {
        return ResponseEntity.status(e.status).body(e.body());
    }

    @ExceptionHandler
    ResponseEntity<Map<String, Object>> unreadable(HttpMessageNotReadableException e) {
        return refused(new ApiError(400, "request", "The request is not valid JSON."));
    }

    // --- sign-in --------------------------------------------------------------------------------------------------------------
    private static ResponseCookie cookie(HttpServletRequest r, String value, long seconds) {
        return ResponseCookie.from(COOKIE, value).path("/").httpOnly(true).sameSite("Strict").secure(r.isSecure()).maxAge(seconds).build();
    }

    @GetMapping("/health")
    Map<String, String> health() {
        db.rows("SELECT id FROM sys_users LIMIT 1");
        return Map.of("status", "ok", "blueprint", Definition.all().blueprint().substring(0, 12));
    }

    @PostMapping("/login")
    ResponseEntity<Map<String, Object>> login(HttpServletRequest r, @RequestBody Map<String, Object> body) {
        Auth.SignedIn in = auth.signIn(text(body, "username"), text(body, "password"));
        return ResponseEntity.ok().header(HttpHeaders.SET_COOKIE, cookie(r, in.token(), 36000).toString()).body(Map.of("token", in.token(), "must_change", in.person().mustChange()));
    }

    @PostMapping("/logout")
    ResponseEntity<Map<String, Boolean>> logout(HttpServletRequest r) {
        anybody(r);
        auth.signOut(token(r));
        return ResponseEntity.ok().header(HttpHeaders.SET_COOKIE, cookie(r, "", 0).toString()).body(DONE);
    }

    @PostMapping("/password")
    Map<String, Boolean> password(HttpServletRequest r, @RequestBody Map<String, Object> body) {
        auth.change(anybody(r), text(body, "old"), text(body, "new"), token(r));
        return DONE;
    }

    @GetMapping("/meta")
    Map<String, Object> meta(HttpServletRequest r) {
        return Meta.of(db, anybody(r));
    }

    // --- records --------------------------------------------------------------------------------------------------------------
    @GetMapping("/records/{entity}")
    Map<String, Object> list(HttpServletRequest r, @PathVariable String entity, @RequestParam Map<String, String> q) {
        return records(r).list(entity, ask(q));
    }

    @PostMapping("/records/{entity}")
    ResponseEntity<String> create(HttpServletRequest r, @PathVariable String entity, @RequestBody Map<String, Object> body) {
        Person p = person(r);
        return once(r, body, p, 201, () -> new Records(db, files, p).create(entity, values(body)));
    }

    @GetMapping("/records/{entity}/export")
    ResponseEntity<byte[]> export(HttpServletRequest r, @PathVariable String entity, @RequestParam Map<String, String> q) {
        byte[] data = ("\uFEFF" + records(r).export(entity, ask(q))).getBytes(StandardCharsets.UTF_8);
        return ResponseEntity.ok().header("Content-Type", "text/csv; charset=UTF-8").header("Content-Disposition", "attachment; filename=\"" + entity + ".csv\"").body(data);
    }

    @PostMapping("/records/{entity}/import")
    Map<String, Object> importAll(HttpServletRequest r, @PathVariable String entity, @RequestBody Map<String, Object> body) {
        return records(r).importAll(entity, text(body, "csv"), Boolean.TRUE.equals(body.get("try")));
    }

    @GetMapping("/records/{entity}/{id:[0-9]{1,18}}")
    Map<String, Object> get(HttpServletRequest r, @PathVariable String entity, @PathVariable long id) {
        return records(r).get(entity, id);
    }

    @PutMapping("/records/{entity}/{id:[0-9]{1,18}}")
    Map<String, Object> update(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @RequestBody Map<String, Object> body) {
        return records(r).update(entity, id, version(body), values(body));
    }

    @DeleteMapping("/records/{entity}/{id:[0-9]{1,18}}")
    Map<String, Boolean> delete(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @RequestParam(defaultValue = "0") String version) {
        records(r).delete(entity, id, number(version, 0));
        return DONE;
    }

    @PostMapping("/records/{entity}/{id:[0-9]{1,18}}/actions/{action}")
    ResponseEntity<String> act(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @PathVariable String action, @RequestBody Map<String, Object> body) {
        Person p = person(r);
        return once(r, body, p, 200, () -> new Records(db, files, p).act(entity, id, action, version(body), comment(body), text(body, "to")));
    }

    @PostMapping("/records/{entity}/{id:[0-9]{1,18}}/reverse")
    ResponseEntity<String> reverse(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @RequestBody Map<String, Object> body) {
        Person p = person(r);
        return once(r, body, p, 201, () -> new Records(db, files, p).reverse(entity, id, comment(body)));
    }

    @GetMapping("/records/{entity}/{id:[0-9]{1,18}}/audit")
    List<Map<String, Object>> audit(HttpServletRequest r, @PathVariable String entity, @PathVariable long id) {
        return records(r).audit(entity, id);
    }

    @GetMapping("/records/{entity}/{id:[0-9]{1,18}}/files")
    List<Map<String, Object>> files(HttpServletRequest r, @PathVariable String entity, @PathVariable long id) {
        return records(r).files(entity, id);
    }

    @PostMapping("/records/{entity}/{id:[0-9]{1,18}}/files")
    ResponseEntity<List<Map<String, Object>>> attach(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @RequestBody Map<String, Object> body) {
        byte[] content;
        try {
            content = Base64.getDecoder().decode(text(body, "content"));
        } catch (IllegalArgumentException e) {
            content = new byte[0];
        }
        return ResponseEntity.status(201).body(records(r).attach(entity, id, text(body, "name"), content));
    }

    @GetMapping("/records/{entity}/{id:[0-9]{1,18}}/files/{file:[0-9]{1,18}}")
    ResponseEntity<byte[]> file(HttpServletRequest r, @PathVariable String entity, @PathVariable long id, @PathVariable long file) {
        Records.Stored f = records(r).file(entity, id, file);
        String name = URLEncoder.encode(f.name(), StandardCharsets.UTF_8).replace("+", "%20");
        return ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM).header("Content-Disposition", "attachment; filename*=UTF-8''" + name).body(f.content());
    }

    @GetMapping("/options/{entity}/{field}")
    List<Map<String, Object>> options(HttpServletRequest r, @PathVariable String entity, @PathVariable String field, @RequestParam(defaultValue = "{}") String parents,
                                      @RequestParam(defaultValue = "") String q) {
        try {
            return records(r).options(entity, field, Definition.JSON.readValue(parents, Map.class), q);
        } catch (JsonProcessingException e) {
            throw new ApiError(400, "filter", "This filter is not known.");
        }
    }

    // --- overview -------------------------------------------------------------------------------------------------------------
    @GetMapping("/reports/{key}")
    Map<String, Object> report(HttpServletRequest r, @PathVariable String key) {
        return records(r).report(key);
    }

    @GetMapping("/dashboard")
    Map<String, Object> dashboard(HttpServletRequest r) {
        Person p = person(r);
        Records records = new Records(db, files, p);
        List<Object> reports = new ArrayList<>();
        Definition.all().reports().forEach((key, x) -> {
            if (!x.dashboard()) return;
            try {
                reports.add(records.report(key));
            } catch (ApiError e) {
                // this report is not for this person
            }
        });
        return Map.of("tasks", records.tasks(), "reports", reports, "notes", db.count(new Database.Sql("FROM sys_notes WHERE member = ? AND seen = ?", p.id(), false)));
    }

    @GetMapping("/notes")
    List<Map<String, Object>> notes(HttpServletRequest r) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> n : db.rows("SELECT * FROM sys_notes WHERE member = ? ORDER BY id DESC LIMIT 100", person(r).id())) {
            Map<String, Object> item = new LinkedHashMap<>();
            for (String k : List.of("id", "at", "entity", "record_id", "message", "message_ar")) item.put(k, k.equals("at") ? Definition.iso(n.get(k)) : n.get(k));
            item.put("seen", n.get("seen") instanceof Boolean b ? b : ((Number) n.get("seen")).intValue() != 0);
            out.add(item);
        }
        return out;
    }

    @PostMapping("/notes/seen")
    Map<String, Boolean> seen(HttpServletRequest r) {
        db.run("UPDATE sys_notes SET seen = ? WHERE member = ?", true, person(r).id());
        return DONE;
    }

    @GetMapping("/views/{entity}")
    List<Map<String, Object>> views(HttpServletRequest r, @PathVariable String entity) {
        return views(person(r), entity);
    }

    private List<Map<String, Object>> views(Person p, String entity) {
        List<Map<String, Object>> out = new ArrayList<>();
        for (Map<String, Object> v : db.rows("SELECT * FROM sys_views WHERE member = ? AND entity = ? ORDER BY name", p.id(), entity)) {
            try {
                out.add(Map.of("id", v.get("id"), "name", v.get("name"), "settings", Definition.JSON.readTree((String) v.get("settings"))));
            } catch (JsonProcessingException e) {
                throw new IllegalStateException(e);
            }
        }
        return out;
    }

    @PostMapping("/views/{entity}")
    List<Map<String, Object>> saveView(HttpServletRequest r, @PathVariable String entity, @RequestBody Map<String, Object> body) {
        Person p = person(r);
        Definition.entity(entity);
        String name = text(body, "name").trim();
        String settings = json(body.get("settings") == null ? Map.of() : body.get("settings"));
        if (name.isEmpty() || name.length() > 80 || settings.length() > 20000) {
            throw new ApiError(422, "validation", "A view needs a name of at most 80 characters.", Map.of("name", "invalid"), List.of());
        }
        db.run("INSERT INTO sys_views (member, entity, name, settings) VALUES (?, ?, ?, ?) ON CONFLICT (member, entity, name) DO UPDATE SET settings = excluded.settings",
                p.id(), entity, name, settings);
        return views(p, entity);
    }

    @DeleteMapping("/views/{entity}")
    List<Map<String, Object>> deleteView(HttpServletRequest r, @PathVariable String entity, @RequestParam long id) {
        Person p = person(r);
        db.run("DELETE FROM sys_views WHERE id = ? AND member = ? AND entity = ?", id, p.id(), entity);
        return views(p, entity);
    }

    // --- people ---------------------------------------------------------------------------------------------------------------
    @GetMapping("/users")
    Object users(HttpServletRequest r) {
        return new People(db, person(r)).users();
    }

    @PostMapping("/users")
    Object addUser(HttpServletRequest r, @RequestBody Map<String, Object> body) {
        return new People(db, person(r)).save(null, body);
    }

    @PutMapping("/users/{id}")
    Object changeUser(HttpServletRequest r, @PathVariable long id, @RequestBody Map<String, Object> body) {
        return new People(db, person(r)).save(id, body);
    }

    @GetMapping("/units")
    Object units(HttpServletRequest r) {
        return new People(db, person(r)).units();
    }

    @PostMapping("/units")
    Object addUnit(HttpServletRequest r, @RequestBody Map<String, Object> body) {
        return new People(db, person(r)).saveUnit(null, body);
    }

    @PutMapping("/units/{id}")
    Object changeUnit(HttpServletRequest r, @PathVariable long id, @RequestBody Map<String, Object> body) {
        return new People(db, person(r)).saveUnit(id, body);
    }

    @PostMapping("/substitute")
    Object substitute(HttpServletRequest r, @RequestBody Map<String, Object> body) {
        return new People(db, person(r)).substitute(text(body, "username"), text(body, "until"));
    }

    @GetMapping("/audit")
    Object auditAll(HttpServletRequest r, @RequestParam(defaultValue = "1") String page) {
        return new People(db, person(r)).audit(number(page, 1));
    }
}
