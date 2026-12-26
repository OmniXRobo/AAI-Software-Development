using System.Data.Common;
using System.Text;
using Microsoft.Data.Sqlite;
using Npgsql;
using NpgsqlTypes;

namespace Application.Core;

/// <summary>The settings from the environment.</summary>
public sealed class Settings(IConfiguration c)
{
    public string AdminPassword { get; } = c["APP_ADMIN_PASSWORD"] ?? "";
    public string Storage { get; } = c["APP_STORAGE"] ?? "storage";
    public bool Postgres { get; } = (c["DB_CONNECTION"] ?? "pgsql") switch
    {
        "pgsql" => true,
        "sqlite" => false,
        _ => throw new InvalidOperationException("DB_CONNECTION must be pgsql or sqlite."),
    };
    public string Connection => Postgres
        ? new NpgsqlConnectionStringBuilder
        {
            Host = c["DB_HOST"] ?? "127.0.0.1", Port = int.Parse(c["DB_PORT"] ?? "5432"), Database = c["DB_DATABASE"] ?? "{{DATABASE}}",
            Username = c["DB_USERNAME"] ?? "{{DATABASE}}", Password = c["DB_PASSWORD"] ?? "", SslMode = Enum.Parse<SslMode>(c["DB_SSLMODE"] ?? "prefer", true),
        }.ConnectionString
        : new SqliteConnectionStringBuilder { DataSource = c["DB_DATABASE"] ?? "application.sqlite", ForeignKeys = true, DefaultTimeout = 20 }.ConnectionString;
}

/// <summary>A part of a query with its values. Values are always bound, never written into the text.</summary>
public sealed class Sql
{
    public StringBuilder Text { get; } = new();
    public List<object?> Values { get; } = [];

    public Sql(string text, params object?[] values) => Add(text, values);

    public Sql Add(string more, params object?[] with)
    {
        Text.Append(more);
        Values.AddRange(with);
        return this;
    }

    public Sql Add(Sql other)
    {
        Text.Append(other.Text);
        Values.AddRange(other.Values);
        return this;
    }
}

/// <summary>One connection for one request, and the few things in which PostgreSQL and SQLite differ.</summary>
public sealed class Database(Settings settings) : IDisposable
{
    private DbConnection? _open;
    private DbTransaction? _transaction;
    private int _parts;

    public Settings Settings => settings;

    private DbConnection Connection()
    {
        if (_open is not null) return _open;
        _open = settings.Postgres ? new NpgsqlConnection(settings.Connection) : new SqliteConnection(settings.Connection);
        _open.Open();
        return _open;
    }

    private DbCommand Command(string text, IReadOnlyList<object?> values)
    {
        var command = Connection().CreateCommand();
        command.Transaction = _transaction;
        var parts = text.Split('?');
        if (parts.Length != values.Count + 1) throw new InvalidOperationException("Values and places differ: " + text);
        var full = new StringBuilder(parts[0]);
        for (var i = 0; i < values.Count; i++)
        {
            full.Append("@p").Append(i).Append(parts[i + 1]);
            var v = values[i] ?? DBNull.Value;
            // PostgreSQL finds the type of a text itself, so the same text works for a date or a number.
            command.Parameters.Add(settings.Postgres
                ? v is string or DBNull ? new NpgsqlParameter($"p{i}", NpgsqlDbType.Unknown) { Value = v } : new NpgsqlParameter($"p{i}", v)
                : new SqliteParameter($"@p{i}", v));
        }
        command.CommandText = full.ToString();
        return command;
    }

    /// <summary>Times come as 2026-12-24T09:30:00 and days as 2026-12-24, from both databases.</summary>
    private static object? Read(DbDataReader reader, int i) => reader.IsDBNull(i) ? null : reader.GetValue(i) switch
    {
        DateTime t => t.ToString(reader.GetDataTypeName(i) == "date" ? "yyyy-MM-dd" : "yyyy-MM-dd'T'HH:mm:ss", System.Globalization.CultureInfo.InvariantCulture),
        DateOnly d => d.ToString("yyyy-MM-dd", System.Globalization.CultureInfo.InvariantCulture),
        int n => (long)n,
        var v => v,
    };

    public List<Dictionary<string, object?>> Rows(Sql q)
    {
        using var command = Command(q.Text.ToString(), q.Values);
        using var reader = command.ExecuteReader();
        var rows = new List<Dictionary<string, object?>>();
        while (reader.Read())
        {
            var row = new Dictionary<string, object?>();
            for (var i = 0; i < reader.FieldCount; i++) row[reader.GetName(i)] = Read(reader, i);
            rows.Add(row);
        }
        return rows;
    }

    public List<Dictionary<string, object?>> Rows(string text, params object?[] values) => Rows(new Sql(text, values));

    public Dictionary<string, object?>? Row(string text, params object?[] values) => Rows(text, values).FirstOrDefault();

    public long Count(Sql from) => Convert.ToInt64(Rows(new Sql("SELECT count(*) AS n ").Add(from))[0]["n"]);

    public int Run(Sql q)
    {
        using var command = Command(q.Text.ToString(), q.Values);
        return command.ExecuteNonQuery();
    }

    public int Run(string text, params object?[] values) => Run(new Sql(text, values));

    /// <summary>Insert and give the new id.</summary>
    public long Insert(string table, Dictionary<string, object?> row) => (long)Rows(new Sql(
        $"INSERT INTO {table} ({string.Join(", ", row.Keys)}) VALUES ({string.Join(", ", row.Keys.Select(_ => "?"))}) RETURNING id", [.. row.Values]))[0]["id"]!;

    /// <summary>Whoever changes a record waits for the one before. SQLite has one writer at a time anyway.</summary>
    public string Lock => settings.Postgres ? " FOR UPDATE" : "";

    /// <summary>All or nothing. Inside another transaction it is a part of it that can fail alone.</summary>
    public T Transaction<T>(Func<T> job)
    {
        if (_transaction is not null)
        {
            var name = $"part{++_parts}";
            _transaction.Save(name);
            try
            {
                return job();
            }
            catch
            {
                _transaction.Rollback(name);
                throw;
            }
        }
        _transaction = Connection().BeginTransaction();
        try
        {
            var result = job();
            _transaction.Commit();
            return result;
        }
        catch
        {
            _transaction.Rollback();
            throw;
        }
        finally
        {
            _transaction.Dispose();
            _transaction = null;
        }
    }

    /// <summary>unique, reference or ""</summary>
    public static string Broken(DbException e) => e switch
    {
        PostgresException { SqlState: "23505" } or SqliteException { SqliteExtendedErrorCode: 2067 } => "unique",
        PostgresException { SqlState: "23503" } or SqliteException { SqliteExtendedErrorCode: 787 or 1811 } => "reference",
        _ => "",
    };

    /// <summary>Runs the steps of the database that have not run yet, each in a transaction of its own.</summary>
    public void Migrate()
    {
        if (!settings.Postgres) Run("PRAGMA journal_mode = WAL");
        Run("CREATE TABLE IF NOT EXISTS sys_migrations (step INTEGER PRIMARY KEY, done_at VARCHAR(30) NOT NULL)");
        for (var step = 1; ; step++)
        {
            var file = Path.Combine(AppContext.BaseDirectory, "database", $"{step:0000}.{(settings.Postgres ? "pgsql" : "sqlite")}.sql");
            if (!File.Exists(file)) return;
            var statements = File.ReadAllText(file).Replace("\r\n", "\n").Split(";\n\n");
            Transaction(() =>
            {
                if (Run("INSERT INTO sys_migrations (step, done_at) VALUES (?, ?) ON CONFLICT DO NOTHING", (long)step, Definition.Now()) == 1)
                {
                    foreach (var text in statements.Where(s => !string.IsNullOrWhiteSpace(s)))
                    {
                        using var command = Connection().CreateCommand();
                        command.Transaction = _transaction;
                        command.CommandText = text;
                        command.ExecuteNonQuery();
                    }
                }
                return 0;
            });
        }
    }

    public void Dispose() => _open?.Dispose();
}
