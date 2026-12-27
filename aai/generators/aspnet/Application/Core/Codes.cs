using System.Text.RegularExpressions;

namespace Application.Core;

/// <summary>Employee number and authentication code: the second proof for decisions that only one person may take. Only a hash of the code is kept, and no message or log names it.</summary>
public static partial class Codes
{
    [GeneratedRegex(@"\A[0-9]{6,12}\z")]
    private static partial Regex Digits();

    private static void Audited(Database db, Person person, string action) =>
        db.Run("INSERT INTO sys_audit (at, username, entity, record_id, action, changes) VALUES (?, ?, 'sys_users', ?, ?, '{}')", Definition.Stored(Definition.Now()), person.Username, person.Id, action);

    private static bool Simple(string code)
    {
        var steps = code.Zip(code.Skip(1), (a, b) => b - a).Distinct().ToList();
        return code.Distinct().Count() < 3 || (steps.Count == 1 && steps[0] is 1 or -1);
    }

    /// <summary>Everybody sets the own code and proves it with the own password.</summary>
    public static void Choose(Database db, Person person, string password, string code)
    {
        if (Definition.All.Codes != true) throw ApiError.NotFound();
        if (!Auth.IsPassword(db, person, password)) throw new ApiError(422, "password", "The present password is wrong.", new() { ["old"] = "invalid" });
        if (!Digits().IsMatch(code)) throw new ApiError(422, "code_form", "A code has 6 to 12 digits.", new() { ["code"] = "invalid" });
        if (Simple(code)) throw new ApiError(422, "code_simple", "This code is too simple.", new() { ["code"] = "invalid" });
        db.Transaction(() =>
        {
            if (db.Run("UPDATE sys_codes SET code = ?, failures = 0, locked_until = NULL WHERE member = ?", Auth.Hash(code), person.Id) != 1)
            {
                throw new ApiError(409, "no_employee_no", "An administrator must first enter your employee number.");
            }
            Audited(db, person, "code_set");
            return 0;
        });
    }

    public static bool Has(Database db, Person person) => Definition.All.Codes == true && db.Row("SELECT code FROM sys_codes WHERE member = ?", person.Id)?["code"] is not null;

    /// <summary>Checks the pair. An attempt is counted before it is looked at, so many at the same moment cannot pass the limit.</summary>
    public static void Prove(Database db, Person person, string number, string code)
    {
        var row = db.Row("SELECT * FROM sys_codes WHERE member = ?", person.Id);
        if (row?["code"] is not string stored) throw new ApiError(422, "no_code", "Set your authentication code on the page of your account first.");
        var limit = Preferences.Of(db, "code_attempts", 3);
        var now = Definition.Stored(Definition.Now());
        if (db.Run("UPDATE sys_codes SET failures = failures + 1 WHERE member = ? AND failures < ? AND (locked_until IS NULL OR locked_until <= ?)", person.Id, (long)limit, now) != 1)
        {
            Lock(db, person, now);
            Audited(db, person, "code_locked");
            throw Locked(db, person);
        }
        var fits = Auth.Fits(code, stored);
        if (fits && string.Equals(number.Trim(), (string)row["employee_no"]!, StringComparison.OrdinalIgnoreCase))
        {
            db.Run("UPDATE sys_codes SET failures = 0, locked_until = NULL WHERE member = ?", person.Id);
            Audited(db, person, "code_accepted");
            return;
        }
        Audited(db, person, "code_refused");
        var after = db.Row("SELECT failures, locked_until FROM sys_codes WHERE member = ?", person.Id)!;
        var left = limit - Convert.ToInt32(after["failures"]);
        if (left <= 0 || (after["locked_until"] is { } until && string.CompareOrdinal(Definition.Iso(until), Definition.Now()) > 0))  // perhaps another attempt has just closed it
        {
            Lock(db, person, now);
            throw Locked(db, person);
        }
        throw new ApiError(422, "wrong_code", $"Employee number or code is wrong. Attempts left: {left}.", new() { ["code"] = "invalid" }) { Number = left };
    }

    /// <summary>Closes the code for some time, once, and tells the administrators.</summary>
    private static void Lock(Database db, Person person, string? now)
    {
        var until = Definition.Stored(Definition.Now(60L * Preferences.Of(db, "code_lock_minutes", 15)));
        if (db.Run("UPDATE sys_codes SET failures = 0, locked_until = ? WHERE member = ? AND (locked_until IS NULL OR locked_until <= ?)", until, person.Id, now) != 1) return;
        foreach (var a in db.Rows("SELECT id FROM sys_users WHERE admin = ? AND active = ?", true, true))
        {
            db.Run("INSERT INTO sys_notes (member, at, entity, record_id, message, message_ar, seen) VALUES (?, ?, 'sys_users', ?, ?, ?, ?)", a["id"], now, person.Id,
                $"The authentication code of {person.Username} is locked after wrong attempts.", $"تم قفل رمز المصادقة للمستخدم {person.Username} بعد محاولات خاطئة.", false);
        }
    }

    private static ApiError Locked(Database db, Person person) =>
        new(422, "code_locked", $"The code is locked until {Definition.Clock(db.Row("SELECT locked_until FROM sys_codes WHERE member = ?", person.Id)!["locked_until"])}.");
}
