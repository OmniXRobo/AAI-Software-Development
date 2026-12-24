namespace App;

/// <summary>Opens the database. The changes in db/*.sql are applied once, in order, when the application starts.</summary>
public sealed class Database(string folder)
{
    public Sqlite Open() => new(Path.Combine(folder, "app.db"));

    public void Migrate()
    {
        Directory.CreateDirectory(folder);
        using var db = Open();
        db.Query("PRAGMA journal_mode = WAL");
        long Version() => (long)db.Query("PRAGMA user_version")[0]["user_version"]!;
        foreach (var file in Directory.GetFiles(Path.Combine(AppContext.BaseDirectory, "db"), "*.sql").Order(StringComparer.Ordinal))
        {
            var number = int.Parse(Path.GetFileName(file).Split('_')[0]);
            if (number <= Version()) continue;
            db.Transaction(() =>
            {
                if (number > Version()) db.Script(File.ReadAllText(file) + $"; PRAGMA user_version = {number}");
                return 0;
            });
        }
    }
}
