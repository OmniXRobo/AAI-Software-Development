using System.Security.Cryptography;
using System.Text;

namespace Application.Core;

/// <summary>Sign-in, sessions and passwords. The database keeps only a hash of each token and password.</summary>
public static class Auth
{
    private const int Rounds = 210_000;
    private const int Seconds = 10 * 3600;

    private static string Random(int bytes) => Convert.ToHexString(RandomNumberGenerator.GetBytes(bytes)).ToLowerInvariant();

    private static string Derive(string password, string salt, int rounds) =>
        Convert.ToHexString(Rfc2898DeriveBytes.Pbkdf2(password, Encoding.UTF8.GetBytes(salt), rounds, HashAlgorithmName.SHA512, 64)).ToLowerInvariant();

    public static string Hash(string password)
    {
        var salt = Random(16);
        return $"pbkdf2${Rounds}${salt}${Derive(password, salt, Rounds)}";
    }

    public static bool Fits(string password, string stored)
    {
        var p = stored.Split('$');
        return CryptographicOperations.FixedTimeEquals(Encoding.ASCII.GetBytes(p[3]), Encoding.ASCII.GetBytes(Derive(password, p[2], int.Parse(p[1]))));
    }

    public static void Good(string password, string username)
    {
        if (password.Length is < 12 or > 200 || password.Contains(username, StringComparison.OrdinalIgnoreCase))
        {
            throw new ApiError(422, "password", "A password has at least 12 characters and does not contain the user name.", new() { ["password"] = "invalid" });
        }
    }

    private static string Digest(string token) => Attachments.Hash(Encoding.UTF8.GetBytes(token));

    private static void Audited(Database db, string username, string action) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, action, changes) VALUES (?, ?, 'sys_users', ?, '{}')", Definition.Stored(Definition.Now()), username, action);

    public static (string Token, Person Person) SignIn(Database db, string username, string password)
    {
        var u = db.Row("SELECT * FROM sys_users WHERE username = ?", username.Trim().ToLowerInvariant());
        var locked = Definition.Iso(u?["locked_until"]) is { } until && string.CompareOrdinal(until, Definition.Now()) > 0;
        // The same work for an unknown name, so the time of the answer does not tell which names exist.
        var fits = Fits(password, (string?)u?["password"] ?? $"pbkdf2${Rounds}$0$0");
        if (u is null || !Person.Yes(u["active"]) || locked || !fits)
        {
            if (u is not null && !locked)
            {
                db.Run("UPDATE sys_users SET failures = failures + 1 WHERE id = ?", u["id"]);
                var shut = db.Run("UPDATE sys_users SET failures = 0, locked_until = ? WHERE id = ? AND failures >= ?", Definition.Stored(Definition.Now(60L * Preferences.Of(db, "sign_in_lock_minutes", 15))), u["id"],
                    (long)Preferences.Of(db, "sign_in_attempts", 5)) == 1;
                foreach (var a in shut ? db.Rows("SELECT id FROM sys_users WHERE admin = ? AND active = ?", true, true) : [])
                {
                    db.Run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, 'sys_users', ?, ?, ?, ?)", a["id"], Definition.Stored(Definition.Now()), u["id"],
                        $"The account {u["username"]} is locked after wrong passwords.", $"تم قفل الحساب {u["username"]} بعد إدخال كلمات مرور خاطئة.", false);
                }
            }
            Audited(db, username.Length > 60 ? username[..60] : username, "sign_in_failed");
            throw new ApiError(401, "sign_in", "User name or password is wrong, or the account is locked for some minutes.");
        }
        db.Run("UPDATE sys_users SET failures = 0, locked_until = NULL WHERE id = ?", u["id"]);
        var token = Random(32);
        db.Run("INSERT INTO sys_sessions (token, member, expires) VALUES (?, ?, ?)", Digest(token), u["id"], Definition.Stored(Definition.Now(Seconds)));
        Audited(db, (string)u["username"]!, "sign_in");
        return (token, Person.Load(db, (long)u["id"]!)!);
    }

    public static Person? Of(Database db, string token) =>
        token != "" && db.Row("SELECT member FROM sys_sessions WHERE token = ? AND expires > ?", Digest(token), Definition.Stored(Definition.Now())) is { } s ? Person.Load(db, (long)s["member"]!) : null;

    public static void SignOut(Database db, string token) => db.Run("DELETE FROM sys_sessions WHERE token = ?", Digest(token));

    public static bool IsPassword(Database db, Person person, string given) => Fits(given, (string)db.Row("SELECT password FROM sys_users WHERE id = ?", person.Id)!["password"]!);

    public static void Change(Database db, Person person, string old, string fresh, string token)
    {
        if (!IsPassword(db, person, old))
        {
            throw new ApiError(422, "password", "The present password is wrong.", new() { ["old"] = "invalid" });
        }
        Good(fresh, person.Username);
        db.Run("UPDATE sys_users SET password = ?, must_change = ? WHERE id = ?", Hash(fresh), false, person.Id);
        db.Run("DELETE FROM sys_sessions WHERE member = ? AND token <> ?", person.Id, Digest(token));
    }

    /// <summary>The first account, only in an empty database. Its password comes from APP_ADMIN_PASSWORD or is written to a file once.</summary>
    public static string? First(Database db, Settings settings)
    {
        if (db.Row($"SELECT id FROM sys_users ORDER BY id{db.Page(1)}") is not null) return null;
        var given = settings.AdminPassword;
        var password = given == "" ? Random(10) : given;
        Good(password, "admin");
        db.Insert("sys_users", new() { ["username"] = "admin", ["name"] = "Administrator", ["password"] = Hash(password), ["active"] = true, ["admin"] = true, ["must_change"] = given == "" });
        if (given != "") return "The account admin has the password from APP_ADMIN_PASSWORD.";
        var file = Path.GetFullPath(Path.Combine(settings.Storage, "first-password.txt"));
        Directory.CreateDirectory(Path.GetDirectoryName(file)!);
        File.Delete(file);
        var options = new FileStreamOptions { Mode = FileMode.CreateNew, Access = FileAccess.Write };
        if (!OperatingSystem.IsWindows()) options.UnixCreateMode = UnixFileMode.UserRead | UnixFileMode.UserWrite;
        using (var writer = new StreamWriter(file, options)) writer.WriteLine(password);
        return $"The first password of admin is in {file}. Change it at the first sign-in and delete the file.";
    }
}
