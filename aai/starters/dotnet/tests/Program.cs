// Runs every *Tests class without a test package, each with its own empty database: dotnet run --project tests
using System.Net;
using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Reflection;
using System.Text.Json;
using App;

Environment.SetEnvironmentVariable("APP_ENV", "test");
int passed = 0, failed = 0;
foreach (var type in Assembly.GetExecutingAssembly().GetTypes().Where(t => t.Name.EndsWith("Tests")).OrderBy(t => t.Name))
{
    Console.WriteLine(type.Name);
    await using var app = await TestApp.Start();
    try { await (Task)type.GetMethod("Run")!.Invoke(null, [app])!; }
    catch (Exception e) { app.Check($"{type.Name}: {e}", false); }
    passed += app.Passed;
    failed += app.Failed;
}
Console.WriteLine($"{passed} passed, {failed} failed");
return failed > 0 || passed == 0 ? 1 : 0;

/// <summary>The application on a free port, with an empty database.</summary>
public sealed class TestApp : IAsyncDisposable
{
    private readonly Microsoft.AspNetCore.Builder.WebApplication app;
    private readonly HttpClient http;
    public string Folder { get; } = Path.Combine(Path.GetTempPath(), "app-" + Guid.NewGuid().ToString("N"));
    public int Passed { get; private set; }
    public int Failed { get; private set; }

    private TestApp()
    {
        app = App.Program.Build(["--urls", "http://127.0.0.1:0", "--Logging:LogLevel:Microsoft.Hosting.Lifetime=Warning"], Folder);
        http = new HttpClient(new HttpClientHandler { UseCookies = false });
    }

    public static async Task<TestApp> Start()
    {
        var test = new TestApp();
        await test.app.StartAsync();
        test.http.BaseAddress = new Uri(test.app.Urls.First());
        return test;
    }

    public void Check(string name, bool ok)
    {
        Console.WriteLine((ok ? "PASS " : "FAIL ") + name);
        if (ok) Passed++; else Failed++;
    }

    public async Task<(int Status, JsonElement Data)> Send(string method, string path, object? body = null, string? token = null)
    {
        using var request = new HttpRequestMessage(new HttpMethod(method), path);
        if (body is not null) request.Content = JsonContent.Create(body);
        if (token is not null) request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", token);
        using var answer = await http.SendAsync(request);
        return ((int)answer.StatusCode, answer.StatusCode == HttpStatusCode.NoContent ? default : await answer.Content.ReadFromJsonAsync<JsonElement>());
    }

    public async Task<string> SignIn(string name) =>
        (await Send("POST", "/auth/login", new { username = name, password = name + "-test-1" })).Data.GetProperty("access_token").GetString()!;

    public async ValueTask DisposeAsync()
    {
        await app.DisposeAsync();
        http.Dispose();
        Directory.Delete(Folder, true);
    }
}
