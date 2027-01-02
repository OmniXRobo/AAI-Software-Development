using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using Application.Core;
using Body = System.Collections.Generic.Dictionary<string, System.Text.Json.JsonElement>;

namespace Application.Web;

/// <summary>The addresses of the application (docs/openapi.json). It only reads the request and writes the answer; Application.Core does the work.</summary>
public static class Api
{
    private const string Cookie = "app_session";
    private static readonly object Done = new { done = true };

    // --- the request --------------------------------------------------------------------------------------------------------
    private static string? Bearer(HttpContext c) => c.Request.Headers.Authorization.ToString() is var h && h.StartsWith("Bearer ", StringComparison.Ordinal) ? h[7..] : null;

    private static string Token(HttpContext c) => Bearer(c) ?? c.Request.Cookies[Cookie] ?? "";

    private static Person Anybody(HttpContext c, Database db)
    {
        var person = Auth.Of(db, Token(c)) ?? throw new ApiError(401, "session", "Sign in first.");
        // A form of a foreign page cannot send this header, so it cannot use the cookie to change something.
        if (!HttpMethods.IsGet(c.Request.Method) && !HttpMethods.IsHead(c.Request.Method) && Bearer(c) is null && c.Request.Headers["X-Requested-With"] != "app")
        {
            throw new ApiError(403, "origin", "The request did not come from this application.");
        }
        // Whoever works for the assistant says so with this header, and then can only read and make new records.
        var assisted = c.Request.Headers.ContainsKey("X-Assistant");
        if (assisted && !HttpMethods.IsGet(c.Request.Method) && !HttpMethods.IsHead(c.Request.Method) && !(c.Request.Path.StartsWithSegments("/api/assistant")
            || (HttpMethods.IsPost(c.Request.Method) && c.Request.RouteValues.ContainsKey("entity") && c.Request.Path.Value!.Count(x => x == '/') == 3 && (c.Request.Path.StartsWithSegments("/api/records") || c.Request.Path.StartsWithSegments("/api/compose")))))
        {
            Assistant.Tried(db, person, $"{c.Request.Method} {c.Request.Path}");
            throw ApiError.ForPeople();
        }
        return person with { Assistant = assisted, Device = Person.DeviceOf(c.Request.Headers.UserAgent.ToString()), Arabic = (c.Request.Headers["X-Language"] is { Count: > 0 } said ? said : c.Request.Query["language"]) == "ar" };
    }

    private static Person Of(HttpContext c, Database db) =>
        Anybody(c, db) is { MustChange: false } person ? person : throw new ApiError(403, "password_change", "Change your password first.");

    private static Records Records(HttpContext c, Database db) => new(db, Of(c, db));

    private static string Text(Body body, string name) => body.TryGetValue(name, out var v) ? Definition.Plain(v)?.ToString() ?? "" : "";

    private static string Comment(Body body) => Text(body, "comment") is var t && t.Length > 2000 ? t[..2000] : t;

    private static long Version(Body body) => long.TryParse(Text(body, "version"), out var v) ? v : 0;

    /// <summary>The person was asked and wants to save anyway.</summary>
    private static bool Sure(Body body) => body.TryGetValue("confirm", out var v) && v.ValueKind == JsonValueKind.True;

    private static Body Values(Body body) => body.TryGetValue("values", out var v) && v.ValueKind == JsonValueKind.Object
        ? v.EnumerateObject().ToDictionary(x => x.Name, x => x.Value) : throw new ApiError(400, "request", "The request needs values.");

    private static int Number(string? text, int other) => int.TryParse(text, out var n) && n >= 0 ? n : other;

    private static T Parsed<T>(string? text, string other)
    {
        try
        {
            return JsonSerializer.Deserialize<T>(string.IsNullOrEmpty(text) ? other : text)!;
        }
        catch (JsonException)
        {
            throw new ApiError(400, "filter", "This filter is not known.");
        }
    }

    private static Ask Asked(HttpContext c)
    {
        var q = c.Request.Query;
        var filter = Parsed<List<JsonElement>>(q["filter"], "[]");
        if (filter.Count > 30) throw new ApiError(400, "filter", "This filter is not known.");
        Behind? behind = null;
        if (q["behind"].ToString() is { Length: > 0 } text)
        {
            var given = Parsed<Body>(text, "{}");
            behind = new Behind(Text(given, "report"), given.TryGetValue("group", out var g) ? Definition.Plain(g)?.ToString() ?? "" : null,
                given.TryGetValue("scope", out var s) && s.ValueKind == JsonValueKind.Object ? s.EnumerateObject().ToDictionary(x => x.Name, x => x.Value) : []);
        }
        return new Ask(filter, q["q"].ToString(), q["sort"].ToString(), q["dir"].ToString(), Number(q["page"], 1), Number(q["size"], 25), behind, q["desk"].ToString());
    }

    /// <summary>The filters above a report, for example {"vehicle_group": 3, "from": "2027-01-01"}.</summary>
    private static Body Scope(HttpContext c) => Parsed<Body>(c.Request.Query["scope"], "{}");

    /// <summary>Does the work once, even when the same request arrives again.</summary>
    private static IResult Once(HttpContext c, Database db, Body body, Person person, int status, Func<object> work)
    {
        string Json(object v) => JsonSerializer.Serialize(v, Definition.Json);
        static IResult Answer(int status, string text) => Results.Text(text, "application/json", Encoding.UTF8, status);
        var key = c.Request.Headers["Idempotency-Key"].ToString();
        if (key == "") return Answer(status, Json(work()));
        if (key.Length > 100) throw new ApiError(400, "idempotency", "The key is too long.");
        var digest = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(c.Request.Method + c.Request.Path + Json(body)))).ToLowerInvariant();
        return db.Transaction(() =>
        {
            if (!db.InsertNew("sys_requests", new() { ["member"] = person.Id, ["request_key"] = key, ["digest"] = digest, ["at"] = Definition.Stored(Definition.Now()), ["status"] = 0L, ["answer"] = "" },
                    "member", "request_key"))
            {
                var old = db.Row("SELECT * FROM sys_requests WHERE member = ? AND request_key = ?", person.Id, key)!;
                return (string)old["digest"]! == digest ? Answer((int)(long)old["status"]!, (string)old["answer"]!) : throw new ApiError(422, "idempotency", "This key belongs to another request.");
            }
            var text = Json(work());
            db.Run("UPDATE sys_requests SET status = ?, answer = ? WHERE member = ? AND request_key = ?", (long)status, text, person.Id, key);
            return Answer(status, text);
        });
    }

    private static async Task Refused(HttpContext c, ApiError e)
    {
        c.Response.StatusCode = e.Status;
        await c.Response.WriteAsJsonAsync(e.Body(), Definition.Json);
    }

    /// <summary>An attempt without permission goes into the log: a refusal, or a record that exists but is not shown to this person.</summary>
    private static void Noted(HttpContext c, ApiError e)
    {
        var db = c.RequestServices.GetRequiredService<Database>();
        var name = c.Request.RouteValues.GetValueOrDefault("entity")?.ToString() ?? "";
        long? id = Definition.All.Entities.ContainsKey(name) && long.TryParse(c.Request.RouteValues.GetValueOrDefault("id")?.ToString(), out var n) && db.Count(new Sql($"FROM {name} WHERE id = ?", n)) > 0 ? n : null;
        if (e.Code != "forbidden" && !(e.Status == 404 && id is not null)) return;
        if (Auth.Of(db, Token(c)) is { } person) People.Refused(db, person, c.Request.Method, c.Request.Path, Definition.All.Entities.ContainsKey(name) ? name : "", id);
    }

    public static void Map(WebApplication app)
    {
        // Map pictures come from another computer only when its address is set (MAP_TILES, for example https://tiles.example.com/{z}/{x}/{y}.png).
        var tiles = app.Configuration["MAP_TILES"] is { Length: > 0 } address && Uri.TryCreate(address.Replace("{s}", "a"), UriKind.Absolute, out var host) && Definition.All.Map is not null ? $" {host.GetLeftPart(UriPartial.Authority)}" : "";
        var pace = app.Services.GetRequiredService<Pace>();
        app.Use(async (c, next) =>
        {
            var h = c.Response.Headers;
            var shown = c.Request.Path.StartsWithSegments("/api/library");  // a manual opens inside a page of this application
            h.XContentTypeOptions = "nosniff";
            h.XFrameOptions = shown ? "SAMEORIGIN" : "DENY";
            h["Referrer-Policy"] = "same-origin";
            h.ContentSecurityPolicy = $"default-src 'self'; img-src 'self' data:{tiles}; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors '{(shown ? "self" : "none")}'; base-uri 'none'; form-action 'self'";
            if (c.Request.Path.StartsWithSegments("/api")) h.CacheControl = "no-store";
            if (Definition.All.Rights is not null) h["X-Rights"] = Definition.Changes.ToString();
            try
            {
                pace.Before(c, Token(c));
                await next(c);
            }
            catch (ApiError e)
            {
                if (e.Status == 401) pace.Refused(c, Token(c));
                if (e.Status is 403 or 404) Noted(c, e);
                await Refused(c, e);
            }
            catch (BadHttpRequestException e) when (e.StatusCode is >= 400 and < 500)
            {
                await Refused(c, new ApiError(e.StatusCode, "request", "The request is not valid."));
            }
            catch (Exception e) when (e is not OperationCanceledException)
            {
                if (Definition.All.Defects is not null)
                {
                    var place = $"{c.Request.Method} {(c.GetEndpoint() as RouteEndpoint)?.RoutePattern.RawText} {c.Request.RouteValues.GetValueOrDefault("entity") ?? c.Request.RouteValues.GetValueOrDefault("key")}".Trim();
                    var number = Defects.Of(c.RequestServices.GetRequiredService<Settings>(), app.Logger, e, place);
                    if (number > 0)
                    {
                        await Refused(c, new ApiError(500, "defect", $"The application made an error. It is recorded with the number DEF-{number}, and the people who correct it know about it.")
                            { Arabic = $"حدث خطأ في التطبيق. تم تسجيله بالرقم DEF-{number} وتم إبلاغ المختصين." });
                        return;
                    }
                }
                else app.Logger.LogError(e, "{Method} {Path}", c.Request.Method, c.Request.Path);
                await Refused(c, new ApiError(500, "server", "The server could not do this. The reason is in its log."));
            }
        });
        app.UseStaticFiles();  // the user interface, built in the folder frontend
        var api = app.MapGroup("/api");
        IResult Json(object v, int status = 200) => Results.Json(v, Definition.Json, statusCode: status);

        api.MapGet("health", (Database db) =>
        {
            db.Rows(new Sql("SELECT id FROM sys_users ORDER BY id").Add(db.Page(1)));
            return Json(new { status = "ok", blueprint = Definition.All.Blueprint[..12] });
        });
        api.MapPost("login", (HttpContext c, Database db, Body body) =>
        {
            var (token, person) = Auth.SignIn(db, Text(body, "username"), Text(body, "password"));
            c.Response.Cookies.Append(Cookie, token, new CookieOptions { HttpOnly = true, SameSite = SameSiteMode.Strict, Secure = c.Request.IsHttps, Path = "/", MaxAge = TimeSpan.FromHours(10) });
            return Json(new { token, person.MustChange });
        });
        api.MapPost("logout", (HttpContext c, Database db) =>
        {
            Anybody(c, db);
            Auth.SignOut(db, Token(c));
            c.Response.Cookies.Delete(Cookie);
            return Json(Done);
        });
        api.MapPost("password", (HttpContext c, Database db, Body body) =>
        {
            Auth.Change(db, Anybody(c, db), Text(body, "old"), Text(body, "new"), Token(c));
            return Json(Done);
        });
        api.MapGet("meta", (HttpContext c, Database db) => Json(Meta.For(db, Anybody(c, db))));

        api.MapGet("records/{entity}", (HttpContext c, Database db, string entity) => Json(Records(c, db).List(entity, Asked(c))));
        api.MapPost("records/{entity}", (HttpContext c, Database db, string entity, Body body) =>
        {
            var person = Of(c, db);
            return Once(c, db, body, person, 201, () => new Records(db, person) { Confirmed = Sure(body) }.Create(entity, Values(body)));
        });
        IResult File(HttpContext c, string name, Func<bool, Table> table)
        {
            var kind = c.Request.Query["format"].ToString();
            if (kind == "xlsx") return Results.File(Xlsx.Write(table(c.Request.Query["language"] == "ar")), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", $"{name}.xlsx");
#if PDF
            if (kind == "pdf") return Results.File(Pdf.Write(table(c.Request.Query["language"] == "ar")), "application/pdf", $"{name}.pdf");
#endif
            throw new ApiError(400, "format", "This file format is not known.");
        }
        api.MapGet("reports/{key}/export", (HttpContext c, Database db, string key) => File(c, key, arabic => Records(c, db).TableOf(key, arabic, Scope(c))));
        api.MapGet("records/{entity}/export", (HttpContext c, Database db, string entity) => c.Request.Query["format"].ToString() is not ("" or "csv")
            ? File(c, entity, arabic => Records(c, db).TableOf(entity, Asked(c), [.. c.Request.Query["columns"].ToString().Split(',', StringSplitOptions.RemoveEmptyEntries)], arabic, c.Request.Query["report"].ToString()))
            :
            Results.File(Encoding.UTF8.GetBytes("\uFEFF" + Records(c, db).Export(entity, Asked(c))), "text/csv; charset=UTF-8", $"{entity}.csv"));
        api.MapPost("records/{entity}/import", (HttpContext c, Database db, string entity, Body body) =>
            Json(Records(c, db).Import(entity, Text(body, "csv"), body.TryGetValue("try", out var t) && t.ValueKind == JsonValueKind.True)));
        api.MapGet("records/{entity}/{id:long}", (HttpContext c, Database db, string entity, long id) => Json(Records(c, db).Get(entity, id)));
        api.MapPut("records/{entity}/{id:long}", (HttpContext c, Database db, string entity, long id, Body body) =>
            Json(new Records(db, Of(c, db)) { Confirmed = Sure(body) }.Update(entity, id, Version(body), Values(body))));
        api.MapDelete("records/{entity}/{id:long}", (HttpContext c, Database db, string entity, long id) =>
        {
            Records(c, db).Delete(entity, id, Number(c.Request.Query["version"], 0));
            return Json(Done);
        });
        api.MapPost("records/{entity}/{id:long}/actions/{action}", (HttpContext c, Database db, string entity, long id, string action, Body body) =>
        {
            var person = Of(c, db);
            var proven = new Records(db, person).Prove(entity, id, action, Version(body), Comment(body), Text(body, "employee_no"), Text(body, "code"));
            body.Remove("code");  // from here on nothing knows the code, also not the digest of the request
            body.Remove("employee_no");
            var values = body.TryGetValue("values", out var v) && v.ValueKind == JsonValueKind.Object ? Values(body) : [];
            return Once(c, db, body, person, 200, () => new Records(db, person).Act(entity, id, action, Version(body), new Records.StepInput(Comment(body), Text(body, "to"), values, proven)));
        });
        api.MapPost("records/{entity}/{id:long}/reverse", (HttpContext c, Database db, string entity, long id, Body body) =>
        {
            var person = Of(c, db);
            return Once(c, db, body, person, 201, () => new Records(db, person).Reverse(entity, id, Comment(body)));
        });
        api.MapPost("records/{entity}/{id:long}/copy", (HttpContext c, Database db, string entity, long id, Body body) =>
        {
            var person = Of(c, db);
            return Once(c, db, body, person, 201, () => new Records(db, person).Copy(entity, id, Text(body, "start")));
        });
        api.MapGet("records/{entity}/{id:long}/audit", (HttpContext c, Database db, string entity, long id) => Json(Records(c, db).Audit(entity, id)));
        api.MapGet("records/{entity}/{id:long}/calendar", (HttpContext c, Database db, string entity, long id) =>
            Json(Records(c, db).Calendar(entity, id, c.Request.Query["from"].ToString(), c.Request.Query["to"].ToString())));
        api.MapGet("records/{entity}/{id:long}/files", (HttpContext c, Database db, string entity, long id) => Json(Records(c, db).Files(entity, id)));
        api.MapPost("records/{entity}/{id:long}/files", (HttpContext c, Database db, string entity, long id, Body body) =>
            Json(Records(c, db).Attach(entity, id, Text(body, "name"), body.TryGetValue("content", out var v) && v.ValueKind == JsonValueKind.String && v.TryGetBytesFromBase64(out var b) ? b : []), 201));
        api.MapGet("records/{entity}/{id:long}/files/{file:long}", (HttpContext c, Database db, string entity, long id, long file) =>
        {
            var (name, content) = Records(c, db).FileOf(entity, id, file);
            return Results.File(content, "application/octet-stream", name);
        });
        api.MapGet("options/{entity}/{field}", (HttpContext c, Database db, string entity, string field) =>
            Json(Records(c, db).Options(entity, field, Parsed<Body>(c.Request.Query["parents"], "{}"), c.Request.Query["q"].ToString())));
        api.MapGet("options/{entity}/{field}/others", (HttpContext c, Database db, string entity, string field) =>
            Json(Records(c, db).Others(entity, field, Parsed<Body>(c.Request.Query["parents"], "{}"), c.Request.Query["q"].ToString())));

        api.MapGet("compose/{entity}/{id:long}", (HttpContext c, Database db, string entity, long id) => Json(Records(c, db).Composed(entity, id)));
        api.MapPost("compose/{entity}", (HttpContext c, Database db, string entity, Body body) =>
        {
            var person = Of(c, db);
            Whole given;
            try
            {
                given = JsonSerializer.SerializeToElement(body).Deserialize<Whole>(Definition.Json)!;
            }
            catch (JsonException)
            {
                throw new ApiError(400, "request", "The request is not valid.");
            }
            var records = new Records(db, person) { Confirmed = Sure(body) };
            if (body.TryGetValue("try", out var t) && t.ValueKind == JsonValueKind.True) return Json(records.Compose(entity, given, Text(body, "step"), Comment(body), true));
            return Once(c, db, body, person, given.Id is null ? 201 : 200, () => records.Compose(entity, given, Text(body, "step"), Comment(body), false));
        });
        api.MapGet("map", (HttpContext c, Database db) => Json(Records(c, db).Places(null)));
        api.MapGet("map/{id:long}", (HttpContext c, Database db, long id) => Json(Records(c, db).Places(id)));
        api.MapGet("map/route", async (HttpContext c, Database db, Routing routing) =>
        {
            var records = Records(c, db);
            (double, double)? At(string name) => long.TryParse(c.Request.Query[name], out var station) ? records.Place(station) : throw new ApiError(400, "request", "The request is not valid.");
            return Json(At("from") is { } a && At("to") is { } b ? await routing.Between(a, b) : new { source = "none" });
        });
        api.MapGet("library", (HttpContext c, Database db) =>
        {
            Of(c, db);
            return Json(Library.Contents());
        });
        api.MapGet("library/{name}", (HttpContext c, Database db, string name) =>
        {
            Of(c, db);
            var (path, kind) = Library.Of(name);
            c.Response.Headers.CacheControl = "private, max-age=3600";
            return Results.File(path, kind, enableRangeProcessing: true);
        });

        api.MapGet("reports/{key}", (HttpContext c, Database db, string key) => Json(Records(c, db).Report(key, Scope(c))));
        api.MapGet("dashboard", (HttpContext c, Database db) =>
        {
            var person = Of(c, db);
            var records = new Records(db, person);
            var reports = new List<object>();
            var on = c.Request.Query["on"].ToString();
            if (on != "" && Definition.All.Dashboards?.Any(d => d.Key == on && person.Has(d.Roles)) != true) throw ApiError.NotFound();
            var scope = Scope(c);
            foreach (var (key, r) in Definition.All.Reports)
            {
                try
                {
                    if (r.Dashboard && (r.On ?? "") == on) reports.Add(records.Report(key, scope));
                }
                catch (ApiError e) when (e.Status is 403 or 404)
                {
                    continue;  // not for this person
                }
            }
            return Json(new { tasks = records.Tasks(), reports, alerts = on == "" ? records.Alerts() : [], notes = db.Count(new Sql("FROM sys_notes WHERE member = ? AND seen = ?", person.Id, false)) });
        });
        api.MapGet("notes", (HttpContext c, Database db) => Json(db.Rows(new Sql("SELECT * FROM sys_notes WHERE member = ? ORDER BY id DESC", Of(c, db).Id).Add(db.Page(100))).Select(n => new
        {
            id = n["id"], at = Definition.Iso(n["at"]), entity = n["entity"], record_id = n["record_id"], message = n["message"], message_ar = n["message_ar"], seen = Person.Yes(n["seen"]),
        }).ToList()));
        api.MapPost("notes/seen", (HttpContext c, Database db) =>
        {
            db.Run("UPDATE sys_notes SET seen = ? WHERE member = ?", true, Of(c, db).Id);
            return Json(Done);
        });

        IResult Views(Database db, Person person, string entity) => Json(db.Rows("SELECT * FROM sys_views WHERE member = ? AND entity = ? ORDER BY name", person.Id, entity)
            .Select(v => new { id = v["id"], name = v["name"], settings = JsonSerializer.Deserialize<JsonElement>((string)v["settings"]!) }).ToList());
        api.MapGet("views/{entity}", (HttpContext c, Database db, string entity) => Views(db, Of(c, db), entity));
        api.MapPost("views/{entity}", (HttpContext c, Database db, string entity, Body body) =>
        {
            var person = Of(c, db);
            Definition.Of(entity);
            var name = Text(body, "name").Trim();
            var settings = body.TryGetValue("settings", out var s) ? s.GetRawText() : "{}";
            if (name.Length is 0 or > 80 || settings.Length > 20000) throw new ApiError(422, "validation", "A view needs a name of at most 80 characters.", new() { ["name"] = "invalid" });
            if (!db.InsertNew("sys_views", new() { ["member"] = person.Id, ["entity"] = entity, ["name"] = name, ["settings"] = settings }, "member", "entity", "name"))
            {
                db.Run("UPDATE sys_views SET settings = ? WHERE member = ? AND entity = ? AND name = ?", settings, person.Id, entity, name);
            }
            return Views(db, person, entity);
        });
        api.MapDelete("views/{entity}", (HttpContext c, Database db, string entity) =>
        {
            var person = Of(c, db);
            db.Run("DELETE FROM sys_views WHERE id = ? AND member = ? AND entity = ?", (long)Number(c.Request.Query["id"], 0), person.Id, entity);
            return Views(db, person, entity);
        });

        api.MapGet("users", (HttpContext c, Database db) => Json(new People(db, Of(c, db)).Users()));
        api.MapPost("users", (HttpContext c, Database db, Body body) => Json(new People(db, Of(c, db)).Save(null, body)));
        api.MapPut("users/{id:long}", (HttpContext c, Database db, long id, Body body) => Json(new People(db, Of(c, db)).Save(id, body)));
        api.MapPost("code", (HttpContext c, Database db, Body body) =>
        {
            Codes.Choose(db, Of(c, db), Text(body, "old"), Text(body, "code"));
            return Json(Done);
        });
        api.MapGet("help", (HttpContext c, Database db) => Json(Manual.All(Of(c, db))));
        api.MapPost("help/questions", (HttpContext c, Database db, Body body) => Json(Manual.Ask(Text(body, "text"), Of(c, db))));
        api.MapPost("defects/{id:long}/analysis", (HttpContext c, Database db, Speech speech, long id) => Json(new Defects(db, Of(c, db)).Analyse(id, speech)));
        api.MapGet("roles", (HttpContext c, Database db) => Json(new Rights(db, Of(c, db)).All()));
        api.MapPut("roles/{role}", (HttpContext c, Database db, string role, Body body) =>
        {
            var changes = body.TryGetValue("rights", out var r) && r.ValueKind == JsonValueKind.Object ? r.EnumerateObject().ToDictionary(x => x.Name, x => x.Value.ValueKind == JsonValueKind.True) : [];
            return Json(new Rights(db, Of(c, db)).Save(role, changes, body.TryGetValue("active", out var a) && a.ValueKind is JsonValueKind.True or JsonValueKind.False ? a.GetBoolean() : null, Text(body, "reason")));
        });
        api.MapDelete("roles/{role}", (HttpContext c, Database db, string role) => Json(new Rights(db, Of(c, db)).Delete(role)));
        api.MapGet("settings", (HttpContext c, Database db) => Json(new Preferences(db, Of(c, db)).All()));
        api.MapPut("settings/{name}", (HttpContext c, Database db, string name, Body body) => Json(new Preferences(db, Of(c, db)).Save(name, Text(body, "value"), Text(body, "source"))));
        api.MapPost("settings/{name}/decide", (HttpContext c, Database db, string name, Body body) => Json(new Preferences(db, Of(c, db)).Decide(name, Text(body, "yes") == "True")));
        api.MapPost("defects", (HttpContext c, Database db, Body body) => Json(new Defects(db, Of(c, db)).Told(Text(body, "kind"), Text(body, "text"), Text(body, "place")), 201));
        api.MapGet("defects", (HttpContext c, Database db) => Json(new Defects(db, Of(c, db)).All(c.Request.Query["state"].ToString(), Number(c.Request.Query["page"], 1))));
        api.MapPost("defects/{id:long}/status", (HttpContext c, Database db, long id, Body body) =>
            Json(new Defects(db, Of(c, db)).Move(id, Text(body, "state"), Text(body, "severity"), Text(body, "version"), Text(body, "note"))));
        api.MapPost("assistant/messages", (HttpContext c, Database db, Speech speech, Body body) =>
        {
            Draft? draft = null;
            Here? here = null;
            try
            {
                if (body.TryGetValue("draft", out var d) && d.ValueKind == JsonValueKind.Object) draft = d.Deserialize<Draft>(Definition.Json);
                if (body.TryGetValue("here", out var h) && h.ValueKind == JsonValueKind.Object) here = h.Deserialize<Here>(Definition.Json);
            }
            catch (JsonException)
            {
                throw new ApiError(400, "request", "The request is not valid.");
            }
            return Json(new Assistant(db, Of(c, db), speech).Say(Text(body, "text"), draft, Text(body, "field"), Text(body, "value"), here));
        });
        api.MapPost("assistant/hear", async (HttpContext c, Database db, Body body) =>
        {
            if (!Assistant.May(Of(c, db), "use")) throw ApiError.Forbidden();
            return Json(new { text = await Voice.Hear(Text(body, "sound"), Text(body, "kind"), Text(body, "language"), c.RequestAborted) });
        });
        api.MapPost("assistant/speak", async (HttpContext c, Database db, Body body) =>
        {
            if (!Assistant.May(Of(c, db), "use")) throw ApiError.Forbidden();
            return Results.Bytes(await Voice.Speak(Text(body, "text"), Text(body, "language"), c.RequestAborted), "audio/mpeg");
        });
        api.MapPost("assistant/confirm", (HttpContext c, Database db, Speech speech, Body body) =>
            Json(new Assistant(db, Of(c, db), speech).Confirm(long.TryParse(Text(body, "proposal"), out var id) ? id : 0, body.TryGetValue("send", out var send) && send.ValueKind == JsonValueKind.True), 201));
        api.MapPost("assistant/fills", (HttpContext c, Database db, Speech speech, Body body) => Json(new Assistant(db, Of(c, db), speech).Filled(Text(body, "entity"),
            body.TryGetValue("fields", out var f) && f.ValueKind == JsonValueKind.Array ? f.EnumerateArray().Select(x => x.ToString()).ToList() : [], body.TryGetValue("stopped", out var s) && s.ValueKind == JsonValueKind.True), 201));
        api.MapGet("assistant/actions", (HttpContext c, Database db) =>
        {
            string Asked(string name) => c.Request.Query[name].ToString();
            return Json(Assistant.Actions(db, Of(c, db), Asked("username"), Asked("result"), Asked("from"), Asked("until"), Number(Asked("page"), 1)));
        });
        api.MapGet("limits", (HttpContext c, Database db) => Json(new People(db, Of(c, db)).Limits()));
        api.MapGet("units", (HttpContext c, Database db) => Json(new People(db, Of(c, db)).Units()));
        api.MapPost("units", (HttpContext c, Database db, Body body) => Json(new People(db, Of(c, db)).SaveUnit(null, body)));
        api.MapPut("units/{id:long}", (HttpContext c, Database db, long id, Body body) => Json(new People(db, Of(c, db)).SaveUnit(id, body)));
        api.MapPost("substitute", (HttpContext c, Database db, Body body) => Json(new People(db, Of(c, db)).Substitute(Text(body, "username"), Text(body, "until"))));
        api.MapGet("audit", (HttpContext c, Database db) => Json(new People(db, Of(c, db)).Audit(Number(c.Request.Query["page"], 1), c.Request.Query["username"].ToString(), c.Request.Query["action"].ToString(), c.Request.Query["from"].ToString(), c.Request.Query["to"].ToString())));
        api.MapGet("audit/export", (HttpContext c, Database db) => File(c, "audit", arabic => new People(db, Of(c, db)).AuditTable(arabic, c.Request.Query["username"].ToString(), c.Request.Query["action"].ToString(), c.Request.Query["from"].ToString(), c.Request.Query["to"].ToString())));

        // The user interface is one page; it reads the address itself.
        app.MapFallback("/api/{**rest}", () => Json(ApiError.NotFound().Body(), 404));
        app.MapFallbackToFile("index.html");
    }
}
