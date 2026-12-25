package application.core;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.PosixFilePermissions;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import javax.crypto.SecretKeyFactory;
import javax.crypto.spec.PBEKeySpec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;

/** Sign-in, sessions and passwords. The database keeps only a hash of each token and password. */
@Component
public class Auth {
    private static final int ROUNDS = 210_000;
    private static final long SECONDS = 10 * 3600;
    private static final SecureRandom RANDOM = new SecureRandom();

    private final Database db;
    private final String given;
    private final Path storage;

    Auth(Database db, @Value("${app.admin-password}") String given, @Value("${app.storage}") String storage) {
        this.db = db;
        this.given = given;
        this.storage = Path.of(storage);
    }

    private static String random(int bytes) {
        byte[] b = new byte[bytes];
        RANDOM.nextBytes(b);
        return HexFormat.of().formatHex(b);
    }

    private static String derive(String password, String salt, int rounds) {
        try {
            PBEKeySpec spec = new PBEKeySpec(password.toCharArray(), salt.getBytes(StandardCharsets.UTF_8), rounds, 512);
            return HexFormat.of().formatHex(SecretKeyFactory.getInstance("PBKDF2WithHmacSHA512").generateSecret(spec).getEncoded());
        } catch (GeneralSecurityException e) {
            throw new IllegalStateException(e);
        }
    }

    static String hash(String password) {
        String salt = random(16);
        return "pbkdf2$" + ROUNDS + "$" + salt + "$" + derive(password, salt, ROUNDS);
    }

    static boolean fits(String password, String stored) {
        String[] p = stored.split("\\$");
        return !password.isEmpty() && MessageDigest.isEqual(p[3].getBytes(StandardCharsets.US_ASCII), derive(password, p[2], Integer.parseInt(p[1])).getBytes(StandardCharsets.US_ASCII));
    }

    static void good(String password, String username) {
        if (password.length() < 12 || password.length() > 200 || password.toLowerCase(Locale.ROOT).contains(username.toLowerCase(Locale.ROOT))) {
            throw new ApiError(422, "password", "A password has at least 12 characters and does not contain the user name.", Map.of("password", "invalid"), java.util.List.of());
        }
    }

    private static String digest(String token) {
        return application.core.Files.sha256(token.getBytes(StandardCharsets.UTF_8));
    }

    private void audited(String username, String action) {
        db.run("INSERT INTO sys_audit (at, username, entity, action, changes) VALUES (?, ?, 'sys_users', ?, '{}')", Definition.now(), username, action);
    }

    /** The token and who it belongs to. */
    public record SignedIn(String token, Person person) { }

    public SignedIn signIn(String username, String password) {
        Map<String, Object> u = db.row("SELECT * FROM sys_users WHERE username = ?", username.trim().toLowerCase(Locale.ROOT));
        String until = u == null ? null : Definition.iso(u.get("locked_until"));
        boolean locked = until != null && until.compareTo(Definition.iso(Definition.now())) > 0;
        // The same work for an unknown name, so the time of the answer does not tell which names exist.
        boolean fits = fits(password, u == null ? "pbkdf2$" + ROUNDS + "$0$0" : (String) u.get("password"));
        if (u == null || !Person.yes(u.get("active")) || locked || !fits) {
            if (u != null && !locked) {
                db.run("UPDATE sys_users SET failures = failures + 1 WHERE id = ?", u.get("id"));
                db.run("UPDATE sys_users SET failures = 0, locked_until = ? WHERE id = ? AND failures >= 5", Definition.later(900), u.get("id"));
            }
            audited(username.substring(0, Math.min(60, username.length())), "sign_in_failed");
            throw new ApiError(401, "sign_in", "User name or password is wrong, or the account is locked for some minutes.");
        }
        long id = Person.number(u.get("id"));
        db.run("UPDATE sys_users SET failures = 0, locked_until = NULL WHERE id = ?", id);
        String token = random(32);
        db.run("INSERT INTO sys_sessions (token, member, expires) VALUES (?, ?, ?)", digest(token), id, Definition.later(SECONDS));
        audited((String) u.get("username"), "sign_in");
        return new SignedIn(token, Person.load(db, id));
    }

    public Person person(String token) {
        Map<String, Object> s = token.isEmpty() ? null : db.row("SELECT member FROM sys_sessions WHERE token = ? AND expires > ?", digest(token), Definition.now());
        return s == null ? null : Person.load(db, Person.number(s.get("member")));
    }

    public void signOut(String token) {
        db.run("DELETE FROM sys_sessions WHERE token = ?", digest(token));
    }

    public void change(Person person, String old, String fresh, String token) {
        if (!fits(old, (String) db.row("SELECT password FROM sys_users WHERE id = ?", person.id()).get("password"))) {
            throw new ApiError(422, "password", "The present password is wrong.", Map.of("old", "invalid"), java.util.List.of());
        }
        good(fresh, person.username());
        db.run("UPDATE sys_users SET password = ?, must_change = ? WHERE id = ?", hash(fresh), false, person.id());
        db.run("DELETE FROM sys_sessions WHERE member = ? AND token <> ?", person.id(), digest(token));
    }

    /** The first account, only in an empty database. Its password comes from APP_ADMIN_PASSWORD or is written to a file once. */
    public String first() {
        if (db.row("SELECT id FROM sys_users LIMIT 1") != null) return null;
        String password = given.isEmpty() ? random(10) : given;
        good(password, "admin");
        Map<String, Object> row = new LinkedHashMap<>();
        row.put("username", "admin");
        row.put("name", "Administrator");
        row.put("password", hash(password));
        row.put("active", true);
        row.put("admin", true);
        row.put("must_change", given.isEmpty());
        db.insert("sys_users", row);
        if (!given.isEmpty()) return "The account admin has the password from APP_ADMIN_PASSWORD.";
        Path file = storage.resolve("first-password.txt");
        try {
            Files.createDirectories(storage);
            Files.deleteIfExists(file);
            if (Files.getFileStore(storage).supportsFileAttributeView("posix")) {
                Files.createFile(file, PosixFilePermissions.asFileAttribute(PosixFilePermissions.fromString("rw-------")));
            }
            Files.writeString(file, password + "\n");
        } catch (IOException e) {
            throw new IllegalStateException(e);
        }
        return "The first password of admin is in " + file.toAbsolutePath() + ". Change it at the first sign-in and delete the file.";
    }
}
