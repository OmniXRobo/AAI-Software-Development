using System.Data.Common;
using System.Text;
#if SQLSERVER
using Microsoft.Data.SqlClient;
#endif
using Microsoft.Data.Sqlite;
using Npgsql;
using NpgsqlTypes;

namespace Application.Core;

/// <summary>The databases on which the application runs. SQL Server only when the application was generated for it.</summary>
public enum Engine { Postgres, Sqlite, SqlServer }

/// <summary>The settings from the environment.</summary>
public sealed class Settings(IConfiguration c)
{
    public string AdminPassword { get; } = c["APP_ADMIN_PASSWORD"] ?? "";
    public string Storage { get; } = c["APP_STORAGE"] ?? "storage";
    public Engine Engine { get; } = (c["DB_CONNECTION"] ?? "{{CONNECTION}}") switch
    {
        "pgsql" => Engine.Postgres,
        "sqlite" => Engine.Sqlite,
#if SQLSERVER
        "sqlsrv" => Engine.SqlServer,
#endif
        _ => throw new InvalidOperationException("DB_CONNECTION must be {{CONNECTIONS}}."),
    };

    public string Connection => Engine switch
    {
        Engine.Postgres => new NpgsqlConnectionStringBuilder
        {
            Host = c["DB_HOST"] ?? "127.0.0.1", Port = int.Parse(c["DB_PORT"] ?? "5432"), Database = c["DB_DATABASE"] ?? "{{DATABASE}}",
            Username = c["DB_USERNAME"] ?? "{{DATABASE}}", Password = c["DB_PASSWORD"] ?? "", SslMode = Enum.Parse<SslMode>(c["DB_SSLMODE"] ?? "prefer", true),
        }.ConnectionString,
#if SQLSERVER
        Engine.SqlServer => SqlServer(),
#endif
        _ => new SqliteConnectionStringBuilder { DataSource = c["DB_DATABASE"] ?? "application.sqlite", ForeignKeys = true, DefaultTimeout = 20 }.ConnectionString,
    };
#if SQLSERVER

    /// <summary>The connection is always encrypted. DB_SSLMODE=require accepts a certificate that nobody signed, for a test server. Without DB_USERNAME
    /// the Windows account of the service signs in.</summary>
    private string SqlServer()
    {
        var host = c["DB_HOST"] ?? "127.0.0.1";
        var made = new SqlConnectionStringBuilder
        {
            DataSource = c["DB_PORT"] is { Length: > 0 } port ? $"{host},{int.Parse(port)}" : host, InitialCatalog = c["DB_DATABASE"] ?? "{{DATABASE}}",
            Encrypt = SqlConnectionEncryptOption.Mandatory, TrustServerCertificate = c["DB_SSLMODE"] == "require", ApplicationName = "{{DATABASE}}",
        };
        if (c["DB_USERNAME"] is { Length: > 0 } name)
        {
            made.UserID = name;
            made.Password = c["DB_PASSWORD"] ?? "";
        }
        else
        {
            made.IntegratedSecurity = true;
        }
        return made.ConnectionString;
    }
#endif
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

/// <summary>A decimal number for the database. SQL Server would round a text to the type of the column before it compares.</summary>
public sealed record Amount(string Text);

/// <summary>One connection for one request, and the few things in which the databases differ.</summary>
public sealed class Database(Settings settings) : IDisposable
{
    private DbConnection? _open;
    private DbTransaction? _transaction;
    private int _parts;

    public Settings Settings => settings;

    private DbConnection Connection()
    {
        if (_open is not null) return _open;
        _open = settings.Engine switch
        {
            Engine.Postgres => new NpgsqlConnection(settings.Connection),
#if SQLSERVER
            Engine.SqlServer => new SqlConnection(settings.Connection),
#endif
            _ => new SqliteConnection(settings.Connection),
        };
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
            command.Parameters.Add(Parameter(i, values[i] ?? DBNull.Value));
        }
        command.CommandText = full.ToString();
        return command;
    }

    private DbParameter Parameter(int i, object v)
    {
#if SQLSERVER
        if (settings.Engine == Engine.SqlServer) return new SqlParameter($"@p{i}", v is Amount a ? System.Data.SqlTypes.SqlDecimal.Parse(a.Text) : v);
#endif
        if (v is Amount amount) v = amount.Text;
        if (settings.Engine == Engine.Sqlite) return new SqliteParameter($"@p{i}", v);
        // PostgreSQL finds the type of a text itself, so the same text works for a date or a number.
        return v is string or DBNull ? new NpgsqlParameter($"p{i}", NpgsqlDbType.Unknown) { Value = v } : new NpgsqlParameter($"p{i}", v);
    }

    /// <summary>Times come as 2026-12-24T09:30:00 and days as 2026-12-24, from every database.</summary>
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
        settings.Engine == Engine.SqlServer
            ? $"INSERT INTO {table} ({string.Join(", ", row.Keys)}) OUTPUT INSERTED.id VALUES ({string.Join(", ", row.Keys.Select(_ => "?"))})"
            : $"INSERT INTO {table} ({string.Join(", ", row.Keys)}) VALUES ({string.Join(", ", row.Keys.Select(_ => "?"))}) RETURNING id", [.. row.Values]))[0]["id"]!;

    /// <summary>Insert unless a row with the same values in <paramref name="key"/> exists. False: it exists, also when somebody else inserts it now.</summary>
    public bool InsertNew(string table, Dictionary<string, object?> row, params string[] key)
    {
        var (names, places) = (string.Join(", ", row.Keys), string.Join(", ", row.Keys.Select(_ => "?")));
        if (settings.Engine != Engine.SqlServer) return Run(new Sql($"INSERT INTO {table} ({names}) VALUES ({places}) ON CONFLICT DO NOTHING", [.. row.Values])) == 1;
        return Run(new Sql($"INSERT INTO {table} ({names}) SELECT {places} WHERE NOT EXISTS (SELECT 1 FROM {table} WITH (UPDLOCK, HOLDLOCK) WHERE {string.Join(" AND ", key.Select(k => $"{k} = ?"))})",
            [.. row.Values, .. key.Select(k => row[k])])) == 1;
    }

    /// <summary>A table whose rows are read to be changed: whoever changes a record waits for the one before. SQLite has one writer at a time anyway.</summary>
    public string Locked(string table) => settings.Engine == Engine.SqlServer ? $"{table} WITH (UPDLOCK, ROWLOCK)" : table;

    /// <summary>The end of a query that reads with <see cref="Locked"/>.</summary>
    public string Lock => settings.Engine == Engine.Postgres ? " FOR UPDATE" : "";

    /// <summary>The end of a query with an order: at most so many rows.</summary>
    public string Page(long size, long skip = 0) =>
        settings.Engine == Engine.SqlServer ? $" OFFSET {skip} ROWS FETCH NEXT {size} ROWS ONLY" : $" LIMIT {size}{(skip > 0 ? $" OFFSET {skip}" : "")}";

    /// <summary>A text in small letters for a search. SQL Server compares it by its characters, which takes less than half the time of a comparison by language.</summary>
    public string Lowered(string column) => settings.Engine == Engine.SqlServer ? $"lower({column}) COLLATE Latin1_General_100_BIN2" : $"lower({column})";

    /// <summary>The same with the first place as a value, so that the database plans the question once for all pages.</summary>
    public Sql Part(long size, long skip) => settings.Engine == Engine.SqlServer ? new Sql($" OFFSET ? ROWS FETCH NEXT {size} ROWS ONLY", skip) : new Sql(Page(size, skip));

    /// <summary>SQL Server gives the average of whole numbers without its decimal places.</summary>
    public string Average(string column) => settings.Engine == Engine.SqlServer ? $"avg(CAST({column} AS DECIMAL(38, 6)))" : $"avg({column})";

    /// <summary>The first letters of a time or a date as text, 10 for the day and 7 for the month, on a clock that is ahead of UTC by some minutes.</summary>
    public string Day(string column, int ahead, int length) => settings.Engine switch
    {
        Engine.SqlServer => $"CONVERT(varchar({length}), {(ahead == 0 ? column : $"DATEADD(minute, {ahead}, {column})")}, 23)",
        Engine.Sqlite => $"strftime('{(length == 7 ? "%Y-%m" : "%Y-%m-%d")}', {column}, '{ahead} minutes')",
        _ => $"to_char({column} + interval '{ahead} minutes', '{(length == 7 ? "YYYY-MM" : "YYYY-MM-DD")}')",
    };

    /// <summary>The day or the month to group by or to compare with a day. SQL Server groups by a date five times as fast as by its text.</summary>
    public string Dated(string column, int ahead, int length) => settings.Engine != Engine.SqlServer ? Day(column, ahead, length)
        : length == 7 ? $"EOMONTH(DATEADD(minute, {ahead}, {column}))" : $"CAST({(ahead == 0 ? column : $"DATEADD(minute, {ahead}, {column})")} AS date)";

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
#if SQLSERVER
        SqlException { Number: 2601 or 2627 } => "unique",
        SqlException { Number: 547 } s when s.Message.Contains("fk_", StringComparison.Ordinal) => "reference",
#endif
        PostgresException { SqlState: "23505" } or SqliteException { SqliteExtendedErrorCode: 2067 } => "unique",
        PostgresException { SqlState: "23503" } or SqliteException { SqliteExtendedErrorCode: 787 or 1811 } => "reference",
        _ => "",
    };

    /// <summary>Runs the steps of the database that have not run yet, each in a transaction of its own.</summary>
    public void Migrate()
    {
        if (settings.Engine == Engine.Sqlite) Run("PRAGMA journal_mode = WAL");
        Run(settings.Engine == Engine.SqlServer
            ? "IF OBJECT_ID('sys_migrations') IS NULL CREATE TABLE sys_migrations (step INTEGER NOT NULL PRIMARY KEY, done_at VARCHAR(30) NOT NULL)"
            : "CREATE TABLE IF NOT EXISTS sys_migrations (step INTEGER PRIMARY KEY, done_at VARCHAR(30) NOT NULL)");
        var kind = settings.Engine switch { Engine.Postgres => "pgsql", Engine.SqlServer => "sqlsrv", _ => "sqlite" };
        for (var step = 1; ; step++)
        {
            var file = Path.Combine(AppContext.BaseDirectory, "database", $"{step:0000}.{kind}.sql");
            if (!File.Exists(file)) break;
            var statements = File.ReadAllText(file).Replace("\r\n", "\n").Split(";\n\n");
            if (settings.Engine == Engine.Sqlite && statements[0].Trim() == "PRAGMA foreign_keys=OFF")
            {
                Remake(step, statements);
                continue;
            }
            Transaction(() =>
            {
                if (InsertNew("sys_migrations", new() { ["step"] = (long)step, ["done_at"] = Definition.Now() }, "step"))
                {
                    if (settings.Engine == Engine.SqlServer) Quick(false); // columns can change only without these indexes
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
        if (settings.Engine == Engine.SqlServer) Quick(true);
        Keep();
    }

    /// <summary>SQLite makes a changed table again. The links between the tables rest meanwhile, which is only possible outside of a transaction,
    /// so such a step has a transaction of its own.</summary>
    private void Remake(int step, string[] statements)
    {
        if (Count(new Sql("FROM sys_migrations WHERE step = ?", (long)step)) > 0) return;
        void Raw(string text)
        {
            using var command = Connection().CreateCommand();
            command.CommandText = text;
            command.ExecuteNonQuery();
        }
        var begun = false;
        try
        {
            foreach (var text in statements.Select(s => s.Trim()).Where(s => s.Length > 0))
            {
                if (text == "COMMIT") InsertNew("sys_migrations", new() { ["step"] = (long)step, ["done_at"] = Definition.Now() }, "step");
                Raw(text);
                begun = text == "BEGIN IMMEDIATE" || begun && text != "COMMIT";
            }
        }
        catch
        {
            if (begun) Raw("ROLLBACK");
            throw;
        }
        finally
        {
            Raw("PRAGMA foreign_keys=ON");
        }
    }

    /// <summary>The database itself refuses to change or remove an entry of the log, also for the account of the application.</summary>
    private void Keep()
    {
        const string Told = "An entry of the log does not change.";
        string[] make = settings.Engine switch
        {
            Engine.SqlServer => [$"IF OBJECT_ID('sys_audit_stays') IS NULL EXEC('CREATE TRIGGER sys_audit_stays ON sys_audit AFTER UPDATE, DELETE AS IF EXISTS (SELECT 1 FROM deleted) BEGIN; THROW 51000, ''{Told}'', 1; END')"],
            Engine.Postgres => [$"CREATE OR REPLACE FUNCTION sys_audit_stays() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION '{Told}'; END $$",
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'sys_audit_stays' AND tgrelid = 'sys_audit'::regclass) THEN "
                + "CREATE TRIGGER sys_audit_stays BEFORE UPDATE OR DELETE ON sys_audit FOR EACH ROW EXECUTE FUNCTION sys_audit_stays(); END IF; END $$"],
            _ => [.. new[] { "UPDATE", "DELETE" }.Select(x => $"CREATE TRIGGER IF NOT EXISTS sys_audit_stays_{x.ToLowerInvariant()} BEFORE {x} ON sys_audit BEGIN SELECT RAISE(ABORT, '{Told}'); END")],
        };
        foreach (var text in make) Run(text);
    }

    /// <summary>Indexes that keep SQL Server quick with many records: by columns for the tables of the reports, only the waiting records for the tasks of a person,
    /// and the texts of a record in one narrow place for a search. A new step of the database takes them away first, and the start of the application makes them again.</summary>
    private void Quick(bool make)
    {
        var reported = Definition.All.Reports.Values.Select(r => r.Entity).ToHashSet();
        foreach (var (table, e) in Definition.All.Entities)
        {
            var texts = Texts(e);
            if (reported.Contains(table))
            {
                var columns = Rows("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?) AND max_length <> -1 AND is_computed = 0", table).Select(r => (string)r["name"]!);
                Index($"cs_{table}", $"CREATE NONCLUSTERED COLUMNSTORE INDEX cs_{table} ON {table} ({string.Join(", ", columns)})");
            }
            if (e.Workflow is not null) Index($"wait_{table}", $"CREATE INDEX wait_{table} ON {table} (id) INCLUDE (sys_waiting) WHERE sys_waiting IS NOT NULL");
            if (texts.Count == 0) continue;
            var there = Rows("SELECT name FROM sys.columns WHERE object_id = OBJECT_ID(?) AND name = 'sys_search'", table).Count > 0;
            if (make && !there) Run($"ALTER TABLE {table} ADD sys_search AS {string.Join(" + nchar(31) + ", texts.Select(n => $"lower(coalesce({n}, N'')) COLLATE Latin1_General_100_BIN2"))}");
            Index($"find_{table}", $"CREATE INDEX find_{table} ON {table} (id) INCLUDE (sys_search)");
            if (!make && there) Run($"ALTER TABLE {table} DROP COLUMN sys_search");

            void Index(string name, string create)
            {
                var found = Rows("SELECT name FROM sys.indexes WHERE object_id = OBJECT_ID(?) AND name = ?", table, name).Count > 0;
                if (found && !make) Run($"DROP INDEX {name} ON {table}");
                if (!found && make) Run(create);
            }
        }
    }

    private static List<string> Texts(Entity e) => [.. e.Fields.Where(f => f.Value.Type == "text").Select(f => f.Key), .. e.Number == "" ? Array.Empty<string>() : ["sys_number"]];

    /// <summary>New records stand in rows inside the index by columns until there are a million of them. Once a day they move into columns, while people keep working.</summary>
    public void Tidy()
    {
        if (settings.Engine != Engine.SqlServer) return;
        foreach (var table in Definition.All.Reports.Values.Select(r => r.Entity).Distinct()) Run($"ALTER INDEX cs_{table} ON {table} REORGANIZE WITH (COMPRESS_ALL_ROW_GROUPS = ON)");
    }

    /// <summary>A table for a list or a report. SQL Server reads it from the index by columns where it has one.</summary>
    public string ByColumns(string entity) =>
        settings.Engine == Engine.SqlServer && Definition.All.Reports.Values.Any(r => r.Entity == entity) ? $"{entity} WITH (INDEX(cs_{entity}))" : entity;

    /// <summary>The rows of a question that may touch a whole table, for a list or a report. With many people at work one processor for each question gives everyone
    /// the earlier answer, and joins by hash do not look up the records one by one.</summary>
    public List<Dictionary<string, object?>> Wide(Sql q)
    {
#if SQLSERVER
        if (settings.Engine != Engine.SqlServer) return Rows(q);
        try
        {
            return Rows(new Sql("").Add(q).Add(" OPTION (HASH JOIN, MAXDOP 1)"));
        }
        catch (SqlException e) when (e.Number == 8622) // these joins are not possible for this question
        {
            return Rows(q);
        }
#else
        return Rows(q);
#endif
    }

    /// <summary>The records that have the text in any field, read from the narrow index. Null where the database has no such index.</summary>
    public Sql? Anywhere(string entity, string pattern) => settings.Engine == Engine.SqlServer && Texts(Definition.Of(entity)).Count > 0
        ? new Sql($" AND id IN (SELECT id FROM {entity} WITH (INDEX(find_{entity})) WHERE sys_search LIKE ? ESCAPE '!')", pattern) : null;

    public void Dispose() => _open?.Dispose();
}
