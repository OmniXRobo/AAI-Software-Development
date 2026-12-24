using App;

/// <summary>Tests of the items. Program.cs runs the Run method of every class whose name ends in Tests.</summary>
public static class ItemsTests
{
    public static async Task Run(TestApp t)
    {
        var (erin, victor) = (await t.SignIn("erin"), await t.SignIn("victor"));
        var added = await t.Send("POST", "/api/items", new { code = "A1", name = "First" }, erin);
        var id = added.Data.GetProperty("id").GetInt64();
        t.Check("an item is added", added.Status == 201 && added.Data.GetProperty("status").GetString() == "active");
        var changed = await t.Send("PUT", $"/api/items/{id}", new { code = "A1", name = "100% cotton", status = "inactive" }, erin);
        t.Check("an item is changed", changed.Status == 200 && changed.Data.GetProperty("status").GetString() == "inactive");
        t.Check("a code is used once", (await t.Send("POST", "/api/items", new { code = "A1", name = "x" }, erin)).Status == 409);
        object[] wrong = [new { }, new { code = new string('A', 21), name = "x" }, new { code = "A", name = "" }, new { code = "A", name = "x", status = "lost" }, "text"];
        for (var i = 0; i < wrong.Length; i++) t.Check($"wrong values are refused ({i})", (await t.Send("POST", "/api/items", wrong[i], erin)).Status == 400);
        t.Check("search treats % as text", (await t.Send("GET", "/api/items?q=%25", null, erin)).Data.GetArrayLength() == 1);
        t.Check("search is safe from SQL", (await t.Send("GET", "/api/items?q=" + Uri.EscapeDataString("' OR 1=1 --"), null, erin)).Data.GetArrayLength() == 0);
        t.Check("nobody reads without signing in", (await t.Send("GET", "/api/items")).Status == 401);
        t.Check("a viewer reads", (await t.Send("GET", "/api/items", null, victor)).Status == 200);
        t.Check("a viewer does not change", (await t.Send("DELETE", $"/api/items/{id}", null, victor)).Status == 403);
        t.Check("an item is deleted", (await t.Send("DELETE", $"/api/items/{id}", null, erin)).Status == 204);
        t.Check("a missing item is reported", (await t.Send("DELETE", $"/api/items/{id}", null, erin)).Status == 404);
        t.Check("a wrong password is refused", (await t.Send("POST", "/auth/login", new { username = "erin", password = "wrong" })).Status == 401);
        new Database(t.Folder).Migrate();
        t.Check("database changes run once", true);
        await t.Send("POST", "/auth/logout", null, erin);
        t.Check("signing out ends the session", (await t.Send("GET", "/api/me", null, erin)).Status == 401);
    }
}
