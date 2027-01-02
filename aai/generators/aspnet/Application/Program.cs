using Application.Core;
using Application.Web;

// The same behaviour on every computer, whatever its language is; and an unknown time zone stops the start, not the first record.
System.Globalization.CultureInfo.DefaultThreadCurrentCulture = System.Globalization.CultureInfo.InvariantCulture;
Definition.Today();

// Starts the application. With the word "tick" it only runs the regular job once and ends.
var builder = WebApplication.CreateBuilder(new WebApplicationOptions { Args = args.Where(a => a != "tick").ToArray(), ContentRootPath = AppContext.BaseDirectory });
builder.Logging.AddFilter("Microsoft.AspNetCore", LogLevel.Warning);  // its lines about requests hold the whole address, and with it what people searched for
builder.Services.AddSingleton(new Settings(builder.Configuration));
builder.Services.AddSingleton(new Speech(builder.Configuration));
builder.Services.AddSingleton<Routing>();
builder.Services.AddSingleton<Pace>();
builder.Services.AddScoped<Database>();
#if SQLSERVER
builder.Services.AddWindowsService();  // Windows can start and stop it as a service; elsewhere this does nothing
#endif
builder.WebHost.ConfigureKestrel(k => k.Limits.MaxRequestBodySize = 20 * 1024 * 1024);
if (!args.Contains("tick"))
{
    builder.WebHost.UseUrls($"http://{builder.Configuration["HOST"] ?? "127.0.0.1"}:{builder.Configuration["PORT"] ?? "8000"}");
    builder.Services.AddHostedService<Regular>();
}
var app = builder.Build();
using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<Database>();
    db.Migrate();
    Records.Adopt(db);
    Rights.Load(db);
    if (args.Contains("tick"))
    {
        Console.WriteLine($"{Records.Tick(db)} records moved.");
        Records.Watch(db);
        return;
    }
    if (Auth.First(db, app.Services.GetRequiredService<Settings>()) is { } said) Console.WriteLine(said);
}
app.UseForwardedHeaders(new() { ForwardedHeaders = Microsoft.AspNetCore.HttpOverrides.ForwardedHeaders.XForwardedProto });
Api.Map(app);
app.Run();

/// <summary>Alerts every minute; escalations and time limits of the workflows every 15 minutes.</summary>
sealed class Regular(IServiceScopeFactory scopes, ILogger<Regular> log) : BackgroundService
{
    protected override async Task ExecuteAsync(CancellationToken stop)
    {
        using var timer = new PeriodicTimer(TimeSpan.FromMinutes(1));
        for (var minute = 0; await timer.WaitForNextTickAsync(stop); minute++)
        {
            try
            {
                using var scope = scopes.CreateScope();
                var db = scope.ServiceProvider.GetRequiredService<Database>();
                Rights.Load(db);  // another process may have changed them
                Records.Watch(db);
                if (minute % 15 == 0) Records.Tick(db);
                if (minute % 1440 == 0) db.Tidy();
            }
            catch (System.Data.Common.DbException e)
            {
                log.LogError(e, "The regular job did not run; it is tried again in a minute.");
                if (Definition.All.Defects is not null) Defects.Of(scopes.CreateScope().ServiceProvider.GetRequiredService<Settings>(), log, e, "regular job");
            }
        }
    }
}
