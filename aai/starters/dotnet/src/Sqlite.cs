using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;

namespace App;

public sealed class SqliteException(string message, int code) : Exception(message)
{
    public bool IsDuplicate => (code & 0xff) == 19;
}

/// <summary>A small connection to SQLite, which Windows itself contains (winsqlite3.dll), so no package is needed.
/// Values are always bound to the statement and never become part of the SQL text.</summary>
public sealed class Sqlite : IDisposable
{
    private const string Lib = "sqlite3";
    private const int Row = 100, Done = 101, OpenReadWriteCreate = 0x6, FullMutex = 0x10000;
    private readonly IntPtr db;

    static Sqlite() => NativeLibrary.SetDllImportResolver(typeof(Sqlite).Assembly, Find);

    private static IntPtr Find(string name, Assembly assembly, DllImportSearchPath? path)
    {
        if (name != Lib) return IntPtr.Zero;
        string[] names = OperatingSystem.IsWindows() ? ["winsqlite3.dll", "sqlite3.dll"] : ["libsqlite3.so.0", "libsqlite3.dylib"];
        foreach (var file in names) if (NativeLibrary.TryLoad(file, out var found)) return found;
        throw new DllNotFoundException("SQLite was not found on this computer (" + string.Join(", ", names) + ")");
    }

    public Sqlite(string file)
    {
        var result = sqlite3_open_v2(Text(file), out db, OpenReadWriteCreate | FullMutex, IntPtr.Zero);
        if (result != 0) { var e = Error(result); sqlite3_close_v2(db); throw e; }
        _ = sqlite3_busy_timeout(db, 15000);
        _ = sqlite3_extended_result_codes(db, 1);
        Run("PRAGMA foreign_keys = ON");
    }

    /// <summary>Runs one statement and gives the rows. Values take the places of the question marks.</summary>
    public List<Dictionary<string, object?>> Query(string sql, params object?[] values)
    {
        Check(sqlite3_prepare_v2(db, Text(sql), -1, out var statement, IntPtr.Zero));
        try
        {
            for (var i = 0; i < values.Length; i++) Bind(statement, i + 1, values[i]);
            var rows = new List<Dictionary<string, object?>>();
            int state;
            while ((state = sqlite3_step(statement)) == Row)
            {
                var row = new Dictionary<string, object?>();
                for (var i = 0; i < sqlite3_column_count(statement); i++) row[Marshal.PtrToStringUTF8(sqlite3_column_name(statement, i))!] = Read(statement, i);
                rows.Add(row);
            }
            if (state != Done) throw Error(state);
            return rows;
        }
        finally { _ = sqlite3_finalize(statement); }
    }

    /// <summary>Runs one statement and gives the number of rows it changed.</summary>
    public int Run(string sql, params object?[] values) { Query(sql, values); return sqlite3_changes(db); }

    /// <summary>Runs a file of statements.</summary>
    public void Script(string sql) => Check(sqlite3_exec(db, Text(sql), IntPtr.Zero, IntPtr.Zero, IntPtr.Zero));

    public long LastId => sqlite3_last_insert_rowid(db);

    /// <summary>Saves everything at the end, or nothing when an error is thrown.</summary>
    public T Transaction<T>(Func<T> work)
    {
        Script("BEGIN IMMEDIATE");
        try { var result = work(); Script("COMMIT"); return result; }
        catch { Script("ROLLBACK"); throw; }
    }

    public void Dispose() => _ = sqlite3_close_v2(db);

    private static void Bind(IntPtr statement, int at, object? value)
    {
        var keepCopy = new IntPtr(-1);
        var result = value switch
        {
            null => sqlite3_bind_null(statement, at),
            string s => sqlite3_bind_text(statement, at, Encoding.UTF8.GetBytes(s), Encoding.UTF8.GetByteCount(s), keepCopy),
            double d => sqlite3_bind_double(statement, at, d),
            _ => sqlite3_bind_int64(statement, at, Convert.ToInt64(value)),
        };
        if (result != 0) throw new SqliteException($"Value {at} could not be used", result);
    }

    private static object? Read(IntPtr statement, int i) => sqlite3_column_type(statement, i) switch
    {
        1 => sqlite3_column_int64(statement, i),
        2 => sqlite3_column_double(statement, i),
        5 => null,
        _ => Marshal.PtrToStringUTF8(sqlite3_column_text(statement, i)),
    };

    private static byte[] Text(string s) => Encoding.UTF8.GetBytes(s + "\0");
    private void Check(int result) { if (result != 0) throw Error(result); }
    private SqliteException Error(int result) => new(Marshal.PtrToStringUTF8(sqlite3_errmsg(db)) ?? "SQLite error", result);

    [DllImport(Lib)] private static extern int sqlite3_open_v2(byte[] file, out IntPtr db, int flags, IntPtr vfs);
    [DllImport(Lib)] private static extern int sqlite3_close_v2(IntPtr db);
    [DllImport(Lib)] private static extern int sqlite3_busy_timeout(IntPtr db, int ms);
    [DllImport(Lib)] private static extern int sqlite3_extended_result_codes(IntPtr db, int on);
    [DllImport(Lib)] private static extern int sqlite3_exec(IntPtr db, byte[] sql, IntPtr callback, IntPtr arg, IntPtr error);
    [DllImport(Lib)] private static extern int sqlite3_prepare_v2(IntPtr db, byte[] sql, int bytes, out IntPtr statement, IntPtr tail);
    [DllImport(Lib)] private static extern int sqlite3_step(IntPtr statement);
    [DllImport(Lib)] private static extern int sqlite3_finalize(IntPtr statement);
    [DllImport(Lib)] private static extern int sqlite3_changes(IntPtr db);
    [DllImport(Lib)] private static extern long sqlite3_last_insert_rowid(IntPtr db);
    [DllImport(Lib)] private static extern IntPtr sqlite3_errmsg(IntPtr db);
    [DllImport(Lib)] private static extern int sqlite3_bind_null(IntPtr statement, int at);
    [DllImport(Lib)] private static extern int sqlite3_bind_int64(IntPtr statement, int at, long value);
    [DllImport(Lib)] private static extern int sqlite3_bind_double(IntPtr statement, int at, double value);
    [DllImport(Lib)] private static extern int sqlite3_bind_text(IntPtr statement, int at, byte[] value, int bytes, IntPtr keep);
    [DllImport(Lib)] private static extern int sqlite3_column_count(IntPtr statement);
    [DllImport(Lib)] private static extern IntPtr sqlite3_column_name(IntPtr statement, int i);
    [DllImport(Lib)] private static extern int sqlite3_column_type(IntPtr statement, int i);
    [DllImport(Lib)] private static extern long sqlite3_column_int64(IntPtr statement, int i);
    [DllImport(Lib)] private static extern double sqlite3_column_double(IntPtr statement, int i);
    [DllImport(Lib)] private static extern IntPtr sqlite3_column_text(IntPtr statement, int i);
}
