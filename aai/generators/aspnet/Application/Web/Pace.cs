using System.Globalization;
using System.Security.Cryptography;
using System.Text;
using System.Threading.RateLimiting;
using Application.Core;

namespace Application.Web;

/// <summary>How many requests are answered in a minute. People never get near these numbers; a program that guesses or floods does.
/// REQUESTS_PER_MINUTE counts for each session, REFUSALS_PER_MINUTE for each address whose sign-ins or sessions are refused.</summary>
public sealed class Pace(IConfiguration c) : IDisposable
{
    private static PartitionedRateLimiter<string> Windows(int most) => PartitionedRateLimiter.Create<string, string>(key => RateLimitPartition.GetFixedWindowLimiter(key,
        _ => new FixedWindowRateLimiterOptions { PermitLimit = most, Window = TimeSpan.FromMinutes(1), QueueLimit = 0 }));

    private static int Most(string? set, int usual) => int.TryParse(set, NumberStyles.None, CultureInfo.InvariantCulture, out var n) && n > 0 ? n : usual;

    private readonly PartitionedRateLimiter<string> _sessions = Windows(Most(c["REQUESTS_PER_MINUTE"], 6000)), _refusals = Windows(Most(c["REFUSALS_PER_MINUTE"], 300));

    private static string Address(HttpContext c) => c.Connection.RemoteIpAddress?.ToString() ?? "";

    private static ApiError Later(HttpContext c)
    {
        c.Response.Headers.RetryAfter = "60";
        return new ApiError(429, "too_many", "Too many requests. Try again in a minute.") { Arabic = "طلبات كثيرة جداً. حاول مرة أخرى بعد دقيقة." };
    }

    public void Before(HttpContext c, string token)
    {
        if (!c.Request.Path.StartsWithSegments("/api")) return;
        using var session = _sessions.AttemptAcquire(token == "" ? Address(c) : Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(token))));
        if (!session.IsAcquired) throw Later(c);
        if (token != "" && !c.Request.Path.StartsWithSegments("/api/login")) return;
        using var refused = _refusals.AttemptAcquire(Address(c), 0);  // none left: this address has been refused too often in this minute
        if (!refused.IsAcquired) throw Later(c);
    }

    /// <summary>A wrong password or an invented session. Opening the sign-in page is no guess.</summary>
    public void Refused(HttpContext c, string token)
    {
        if (token == "" && !c.Request.Path.StartsWithSegments("/api/login")) return;
        using var one = _refusals.AttemptAcquire(Address(c));
    }

    public void Dispose()
    {
        _sessions.Dispose();
        _refusals.Dispose();
    }
}
