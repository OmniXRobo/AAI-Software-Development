using System.Diagnostics;
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Net.Sockets;
using System.Text.Json;
using Application.Core;
using Xunit;

namespace Tests;

/// <summary>The real program with an empty database.</summary>
public sealed class Server : IDisposable
{
    public const string Password = "Only-for-tests-42";
    private readonly Process _process;
    private readonly string _folder = Directory.CreateTempSubdirectory("application").FullName;
    public HttpClient Http { get; }

    public Server()
    {
        using (var probe = new TcpListener(IPAddress.Loopback, 0))
        {
            probe.Start();
            Http = new HttpClient(new HttpClientHandler { UseCookies = false, UseProxy = false }) { BaseAddress = new Uri($"http://127.0.0.1:{((IPEndPoint)probe.LocalEndpoint).Port}/api/") };
        }
        var start = new ProcessStartInfo("dotnet", $"\"{Path.Combine(AppContext.BaseDirectory, "Application.dll")}\"") { WorkingDirectory = _folder };
        foreach (var (k, v) in new Dictionary<string, string>
                 {
                     ["DB_CONNECTION"] = "sqlite", ["DB_DATABASE"] = Path.Combine(_folder, "test.sqlite"), ["APP_STORAGE"] = _folder, ["APP_ADMIN_PASSWORD"] = Password,
                     ["PORT"] = Http.BaseAddress!.Port.ToString(), ["Logging__LogLevel__Default"] = "Warning",
                 }) start.Environment[k] = v;
        _process = Process.Start(start)!;
        for (var i = 0; i < 150; i++)
        {
            try
            {
                if (Http.GetAsync("health").Result.IsSuccessStatusCode) return;
            }
            catch (AggregateException)
            {
                Thread.Sleep(200);
            }
        }
        throw new InvalidOperationException("The application did not start.");
    }

    public void Dispose()
    {
        _process.Kill(true);
        _process.WaitForExit();
        Http.Dispose();
        Directory.Delete(_folder, true);
    }
}

/// <summary>What must hold for every entity, whatever the blueprint says.</summary>
public sealed class ApiTest(Server server) : IClassFixture<Server>
{
    private int Send(HttpMethod method, string path, object? body, string? token, string? cookie = null)
    {
        using var request = new HttpRequestMessage(method, path) { Content = body is null ? null : JsonContent.Create(body) };
        if (token is not null) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        if (cookie is not null) request.Headers.Add("Cookie", cookie);
        return (int)server.Http.Send(request).StatusCode;
    }

    private string? SignIn(string name, string password = Server.Password)
    {
        var answer = server.Http.PostAsJsonAsync("login", new { username = name, password }).Result.Content.ReadFromJsonAsync<JsonElement>().Result;
        return answer.TryGetProperty("token", out var t) ? t.GetString() : null;
    }

    private void Account(string name) => Assert.Equal(200, Send(HttpMethod.Post, "users", new { username = name, name, password = Server.Password, must_change = false }, SignIn("admin")));

    [Fact]
    public void NothingWithoutSignIn()
    {
        foreach (var path in Definition.All.Entities.Keys.Select(n => $"records/{n}").Concat(["meta", "users"]))
        {
            Assert.Equal(401, Send(HttpMethod.Get, path, null, null));
            Assert.Equal(401, Send(HttpMethod.Get, path, null, "wrong"));
        }
    }

    [Fact]
    public void AnAccountWithoutARoleChangesNothing()
    {
        Account("nobody");
        var token = SignIn("nobody");
        foreach (var (name, e) in Definition.All.Entities)
        {
            Assert.Equal(403, Send(HttpMethod.Post, $"records/{name}", new { values = new { } }, token));
            Assert.Equal(e.Access["read"].Contains("*") ? 200 : 403, Send(HttpMethod.Get, $"records/{name}", null, token));
        }
        Assert.Equal(403, Send(HttpMethod.Get, "users", null, token));
        Assert.Equal(403, Send(HttpMethod.Get, "audit", null, token));
    }

    [Fact]
    public void TheAccountIsLockedAfterFiveWrongPasswords()
    {
        Account("locked");
        for (var i = 0; i < 5; i++) Assert.Null(SignIn("locked", "wrong"));
        Assert.Null(SignIn("locked"));
    }

    [Fact]
    public void ACookieAloneChangesNothing() =>
        Assert.Equal(403, Send(HttpMethod.Post, "units", new { kind = "company", code = "A", name = "A" }, null, $"app_session={SignIn("admin")}"));

    private JsonElement Make(string path, object body, string? token)
    {
        using var request = new HttpRequestMessage(HttpMethod.Post, path) { Content = JsonContent.Create(body) };
        request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        using var answer = server.Http.Send(request);
        Assert.True(answer.IsSuccessStatusCode, $"{path}: {(int)answer.StatusCode}");
        return answer.Content.ReadFromJsonAsync<JsonElement>().Result;
    }

    /// <summary>A value for a needed field, or null when it has to come from another record.</summary>
    private static object? Any(Field f) => f switch
    {
        { Values.Count: > 0 } => Definition.Plain(f.Values[0].Value),
        { Type: "text" or "longtext" } => "Test",
        { Type: "integer" or "decimal" } => f.Min is { } least ? Definition.Plain(least) : 1,
        { Type: "boolean" } => true,
        { Type: "date" } => "2031-03-01",
        _ => null,
    };

    /// <summary>Records that count as days of a person: no day twice, and never more in a year than the limit.</summary>
    [Fact]
    public void NobodyTakesADayTwiceOrMoreDaysThanAYearHas()
    {
        foreach (var (name, e) in Definition.All.Entities)
        {
            if (e.PersonDays is not { } d || e.Access["create"].FirstOrDefault(r => r != "*") is not { } role) continue;
            var values = e.Fields.Where(f => f.Value.Required && !f.Value.Given).ToDictionary(f => f.Key, f => Any(f.Value));
            if (values.ContainsValue(null) || e.Creates is not null || e.Checks is not null) continue; // depends on other records
            var unit = Make("units", new { kind = "company", code = $"D-{name}"[..Math.Min(30, name.Length + 2)], name = "Days" }, SignIn("admin")).EnumerateArray().Last().GetProperty("id").GetInt64();
            var person = $"days-{name}"[..Math.Min(60, name.Length + 5)];
            Make("users", new { username = person, name = person, password = Server.Password, must_change = false, org = unit, roles = new[] { new { role } } }, SignIn("admin"));
            var token = SignIn(person);
            int Ask(DateOnly from, int days, string kind)
            {
                (values[d.From], values[d.To]) = ($"{from:yyyy-MM-dd}", $"{from.AddDays(days - 1):yyyy-MM-dd}");
                if (kind != "") values[d.Kind] = kind;
                return Send(HttpMethod.Post, $"records/{name}", new { values }, token);
            }
            foreach (var limit in d.Limits)
            {
                var most = Definition.All.Settings![limit.Setting].Default;
                if (most < 365) Assert.Equal(422, Ask(new(2031, 1, 1), most + 1, limit.Value));
                if (most is > 0 and < 365 && Ask(new(2031, 1, 1), most, limit.Value) == 201) Assert.Equal(422, Ask(new(2031, 12, 31), 1, limit.Value));
            }
            if (d.Apart && Ask(new(2033, 3, 1), 2, "") == 201) Assert.Equal(422, Ask(new(2033, 3, 2), 2, ""));
        }
    }
}
