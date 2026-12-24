namespace App;

/// <summary>The request breaks a rule. The status is the HTTP answer.</summary>
public sealed class Refused(string message, int status = 400) : Exception(message)
{
    public int Status { get; } = status;
}

public sealed record ItemInput(string? Code, string? Name, string? Status);

/// <summary>Items: the example to copy for each kind of record. Rules live here, away from HTTP, so tests can call them.</summary>
public sealed class Items(Database database)
{
    public List<Dictionary<string, object?>> Search(string? text)
    {
        var like = "%" + (text ?? "").Replace("\\", "\\\\").Replace("%", "\\%").Replace("_", "\\_") + "%";
        using var db = database.Open();
        return db.Query("SELECT * FROM items WHERE code LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' ORDER BY code LIMIT 200", like, like);
    }

    public Dictionary<string, object?> Save(ItemInput? data, long? id = null)
    {
        var (code, name, status) = Clean(data);
        var now = DateTimeOffset.UtcNow.ToString("O");
        using var db = database.Open();
        try
        {
            if (id is null)
            {
                db.Run("INSERT INTO items (code, name, status, updated_at) VALUES (?, ?, ?, ?)", code, name, status, now);
                id = db.LastId;
            }
            else if (db.Run("UPDATE items SET code=?, name=?, status=?, updated_at=? WHERE id=?", code, name, status, now, id) == 0)
            {
                throw new Refused("There is no such item", 404);
            }
        }
        catch (SqliteException e) when (e.IsDuplicate) { throw new Refused("This code is already used", 409); }
        return db.Query("SELECT * FROM items WHERE id=?", id)[0];
    }

    public void Delete(long id)
    {
        using var db = database.Open();
        if (db.Run("DELETE FROM items WHERE id=?", id) == 0) throw new Refused("There is no such item", 404);
    }

    private static (string Code, string Name, string Status) Clean(ItemInput? data)
    {
        var (code, name) = (data?.Code?.Trim() ?? "", data?.Name?.Trim() ?? "");
        var status = string.IsNullOrWhiteSpace(data?.Status) ? "active" : data.Status.Trim();
        if (code.Length is < 1 or > 20) throw new Refused("The code must have 1 to 20 characters");
        if (name.Length is < 1 or > 100) throw new Refused("The name must have 1 to 100 characters");
        if (status is not ("active" or "inactive")) throw new Refused("The status must be active or inactive");
        return (code, name, status);
    }
}
