// The web application. Start it with: dotnet run --project src --urls http://127.0.0.1:5000
using Microsoft.Extensions.FileProviders;

namespace App;

public sealed record Credentials(string? Username, string? Password);

public static class Program
{
    public static void Main(string[] args) => Build(args, Environment.GetEnvironmentVariable("APP_DATA") ?? Path.Combine(Directory.GetCurrentDirectory(), "data")).Run();

    public static WebApplication Build(string[] args, string folder)
    {
        var database = new Database(folder);
        database.Migrate();
        var (items, accounts) = (new Items(database), new Accounts(database));
        if (Environment.GetEnvironmentVariable("APP_ENV") is "dev" or "test") // test accounts never exist in production
        {
            accounts.Create("erin", "erin-test-1", "editor");
            accounts.Create("victor", "victor-test-1", "viewer");
        }
        var builder = WebApplication.CreateBuilder(new WebApplicationOptions { Args = args, ContentRootPath = AppContext.BaseDirectory });
        builder.Logging.SetMinimumLevel(LogLevel.Warning).AddFilter("Microsoft.Hosting.Lifetime", LogLevel.Information);
        var app = builder.Build();

        app.Use(async (context, next) =>
        {
            context.Response.Headers.ContentSecurityPolicy = "default-src 'self'; img-src 'self' data:";
            context.Response.Headers.XContentTypeOptions = "nosniff";
            try { await next(context); }
            catch (Exception e) when (!context.Response.HasStarted)
            {
                var (status, message) = e switch
                {
                    Refused refused => (refused.Status, refused.Message),
                    BadHttpRequestException => (400, "The request is not valid"),
                    _ => (500, "Something went wrong"),
                };
                if (status == 500) app.Logger.LogError(e, "The request failed"); // the details stay on the server
                context.Response.StatusCode = status;
                await context.Response.WriteAsJsonAsync(new { error = message });
            }
        });
        var web = new PhysicalFileProvider(Path.Combine(AppContext.BaseDirectory, "web"));
        app.UseDefaultFiles(new DefaultFilesOptions { FileProvider = web });
        app.UseStaticFiles(new StaticFileOptions { FileProvider = web });

        static string? Token(HttpContext context) => context.Request.Headers.Authorization.ToString() is var bearer && bearer.StartsWith("Bearer ", StringComparison.OrdinalIgnoreCase)
            ? bearer[7..].Trim() : context.Request.Cookies["session"];
        // Every route names the permission it needs.
        Person Need(HttpContext context, string permission)
        {
            var person = accounts.Find(Token(context)) ?? throw new Refused("Sign in first", 401);
            return Accounts.May(person, permission) ? person : throw new Refused("Your role does not allow this", 403);
        }
        static async Task<T?> Body<T>(HttpContext context) where T : class
        {
            try { return await context.Request.ReadFromJsonAsync<T>(); }
            catch (Exception e) when (e is System.Text.Json.JsonException or InvalidOperationException) { return null; }
        }

        app.MapGet("/health", () => { using var db = database.Open(); db.Query("SELECT 1"); return new { status = "ok" }; });
        app.MapPost("/auth/login", async (HttpContext context) =>
        {
            var sent = await Body<Credentials>(context);
            var token = accounts.SignIn(sent?.Username, sent?.Password) ?? throw new Refused("Wrong username or password", 401);
            context.Response.Cookies.Append("session", token, new CookieOptions { HttpOnly = true, SameSite = SameSiteMode.Strict, Secure = context.Request.IsHttps });
            return Results.Json(new { access_token = token, role = accounts.Find(token)!.Role });
        });
        app.MapPost("/auth/logout", (HttpContext context) => { accounts.SignOut(Token(context)); context.Response.Cookies.Delete("session"); return new { ok = true }; });
        app.MapGet("/api/me", (HttpContext context) => { var p = Need(context, "items.view"); return new { username = p.Username, role = p.Role, can_edit = Accounts.May(p, "items.edit") }; });
        app.MapGet("/api/items", (HttpContext context, string? q) => { Need(context, "items.view"); return items.Search(q); });
        app.MapPost("/api/items", async (HttpContext context) => { Need(context, "items.edit"); return Results.Json(items.Save(await Body<ItemInput>(context)), statusCode: 201); });
        app.MapPut("/api/items/{id:long}", async (HttpContext context, long id) => { Need(context, "items.edit"); return Results.Json(items.Save(await Body<ItemInput>(context), id)); });
        app.MapDelete("/api/items/{id:long}", (HttpContext context, long id) => { Need(context, "items.edit"); items.Delete(id); return Results.NoContent(); });
        return app;
    }
}
