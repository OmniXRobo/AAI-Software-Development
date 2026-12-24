using System.Security.Cryptography;
using System.Text;

namespace App;

public sealed record Person(string Username, string Role);

/// <summary>Sign-in: passwords as salted PBKDF2 hashes, sessions as random tokens of which only a hash is stored.</summary>
public sealed class Accounts(Database database)
{
    public static readonly Dictionary<string, string[]> Permissions = new()
    {
        ["editor"] = ["items.view", "items.edit"],
        ["viewer"] = ["items.view"],
    };
    private static readonly TimeSpan Open = TimeSpan.FromMinutes(30);
    // Checked for unknown names, so they take as long as known ones.
    private static readonly string Nobody = new string('0', 32) + ":" + new string('0', 64);

    public static bool May(Person person, string permission) => Permissions.TryGetValue(person.Role, out var all) && all.Contains(permission);

    public void Create(string username, string password, string role)
    {
        if (password.Length < 8) throw new ArgumentException("The password is too short");
        var salt = RandomNumberGenerator.GetBytes(16);
        using var db = database.Open();
        db.Run("INSERT OR IGNORE INTO users (username, role, password_hash) VALUES (?, ?, ?)", username, role, Convert.ToHexString(salt) + ":" + Convert.ToHexString(Hash(password, salt)));
    }

    public string? SignIn(string? username, string? password)
    {
        using var db = database.Open();
        var user = db.Query("SELECT * FROM users WHERE username=?", username ?? "").FirstOrDefault();
        var parts = ((string?)user?["password_hash"] ?? Nobody).Split(':');
        var right = CryptographicOperations.FixedTimeEquals(Hash(password ?? "", Convert.FromHexString(parts[0])), Convert.FromHexString(parts[1]));
        if (!right || user is null) return null;
        var token = Convert.ToHexString(RandomNumberGenerator.GetBytes(32));
        db.Run("DELETE FROM sessions WHERE expires_at<?", DateTimeOffset.UtcNow.ToUnixTimeSeconds());
        db.Run("INSERT INTO sessions (token_hash, username, expires_at) VALUES (?, ?, ?)", HashToken(token), user["username"], Until());
        return token;
    }

    /// <summary>The person behind a token. Every request keeps the session open for another half hour.</summary>
    public Person? Find(string? token)
    {
        if (string.IsNullOrEmpty(token)) return null;
        using var db = database.Open();
        var row = db.Query("SELECT u.username, u.role FROM sessions s JOIN users u ON u.username=s.username WHERE s.token_hash=? AND s.expires_at>?", HashToken(token), DateTimeOffset.UtcNow.ToUnixTimeSeconds()).FirstOrDefault();
        if (row is null) return null;
        db.Run("UPDATE sessions SET expires_at=? WHERE token_hash=?", Until(), HashToken(token));
        return new Person((string)row["username"]!, (string)row["role"]!);
    }

    public void SignOut(string? token)
    {
        if (string.IsNullOrEmpty(token)) return;
        using var db = database.Open();
        db.Run("DELETE FROM sessions WHERE token_hash=?", HashToken(token));
    }

    private static long Until() => DateTimeOffset.UtcNow.Add(Open).ToUnixTimeSeconds();
    private static string HashToken(string token) => Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(token)));
    private static byte[] Hash(string password, byte[] salt) => Rfc2898DeriveBytes.Pbkdf2(password, salt, 600_000, HashAlgorithmName.SHA256, 32);
}
