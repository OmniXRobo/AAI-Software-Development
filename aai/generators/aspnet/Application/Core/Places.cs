using System.Globalization;
using System.Text.Json;
using Row = System.Collections.Generic.Dictionary<string, object?>;

namespace Application.Core;

public sealed partial class Records
{
    /// <summary>What a map needs: the stations with their places, and the trips with their legs and stops. The position of a trip is the last one that somebody recorded at a station, not a position by satellite.</summary>
    public object Places(long? id)
    {
        var m = Definition.All.Map ?? throw ApiError.NotFound();
        _access.Require(m.Roles);
        var trips = id is long one ? [Find(m.Entity, one)]
            : db.Rows(new Sql("SELECT *").Add(Visible(m.Entity, "read")).Add(" AND ").Add(Access.In("sys_state", [.. m.Active])).Add($" ORDER BY id DESC{db.Page(100)}"));
        var (s, names) = (m.Stops, new HashSet<long>());
        var found = trips.Select(t =>
        {
            var legs = db.Rows($"SELECT * FROM {m.Legs.Entity} WHERE {m.Legs.Link} = ? ORDER BY {m.Legs.Order}, id", t["id"]).Select(l =>
            {
                var stops = s is null ? [] : db.Rows($"SELECT * FROM {s.Entity} WHERE {s.Link} = ? ORDER BY {s.Order}, id", l["id"]).Where(x => x[s.Station] is long)
                    .Select(x => new { station = (long)x[s.Station]!, kind = s.Kind == "" ? null : x[s.Kind] }).ToList();
                foreach (var n in stops.Select(x => x.station).Append((long)l[m.Legs.From]!).Append((long)l[m.Legs.To]!)) names.Add(n);
                return new { id = l["id"], order = l[m.Legs.Order], from = (long)l[m.Legs.From]!, to = (long)l[m.Legs.To]!, state = l["sys_state"] ?? "", planned = Definition.Iso(l[m.Legs.Planned]),
                    departed = Definition.Iso(l[m.Legs.Departed]), arrived = Definition.Iso(l[m.Legs.Arrived]), stops };
            }).ToList();
            var last = legs.LastOrDefault(l => l.departed is not null);
            return new { id = t["id"], title = Named(m.Entity, t), state = t["sys_state"] ?? "", legs,
                position = last is null ? null : new { station = last.arrived is null ? last.from : last.to, leg = last.id, at = last.arrived ?? last.departed, moving = last.arrived is null } };
        }).ToList();
        var there = names.Count == 0 ? [] : db.Rows(new Sql($"SELECT * FROM {m.Station} WHERE ").Add(Access.In("id", [.. names.Select(n => (object?)n)])));
        Title(m.Station, there.Select(x => x["id"]));
        return new { stations = there.Select(x => new { id = x["id"], title = _titles[m.Station].GetValueOrDefault((long)x["id"]!, ""), latitude = Degrees(x[m.Latitude]), longitude = Degrees(x[m.Longitude]) }).ToList(), trips = found };
    }

    private static double? Degrees(object? v) => v is null ? null : Convert.ToDouble(v is string s ? decimal.Parse(s, CultureInfo.InvariantCulture) : v, CultureInfo.InvariantCulture);

    /// <summary>The places of two stations that this person may choose; null when one has no place.</summary>
    public (double Latitude, double Longitude)? Place(long station)
    {
        var m = Definition.All.Map ?? throw ApiError.NotFound();
        var r = Find(m.Station, station);
        return Degrees(r[m.Latitude]) is { } lat && Degrees(r[m.Longitude]) is { } lon ? (lat, lon) : null;
    }
}

/// <summary>Distance and duration between stations. A routing service with the interface of OSRM gives them when its address is set (ROUTING_URL); otherwise there is only the straight line, and the answer says so.</summary>
public sealed class Routing(IConfiguration c, ILogger<Routing> log)
{
    private static readonly HttpClient Client = new() { Timeout = TimeSpan.FromSeconds(6) };
    private readonly string _url = (c["ROUTING_URL"] ?? "").TrimEnd('/');

    public async Task<object> Between((double Latitude, double Longitude) a, (double Latitude, double Longitude) b)
    {
        var straight = Math.Round(Straight(a, b), 1);
        if (_url == "") return new { source = "none", straight };
        string At((double Latitude, double Longitude) p) => FormattableString.Invariant($"{p.Longitude:F6},{p.Latitude:F6}");
        try
        {
            using var answer = JsonDocument.Parse(await Client.GetStringAsync($"{_url}/route/v1/driving/{At(a)};{At(b)}?overview=simplified&geometries=geojson"));
            var route = answer.RootElement.GetProperty("routes")[0];
            return new
            {
                source = "routing", straight, distance = Math.Round(route.GetProperty("distance").GetDouble() / 1000, 1), minutes = (int)Math.Ceiling(route.GetProperty("duration").GetDouble() / 60),
                line = route.GetProperty("geometry").GetProperty("coordinates").Clone(),
            };
        }
        catch (Exception e) when (e is HttpRequestException or TaskCanceledException or JsonException or KeyNotFoundException or InvalidOperationException or IndexOutOfRangeException)
        {
            log.LogWarning("The routing service gave no answer: {Reason}", e.Message);
            return new { source = "unavailable", straight };
        }
    }

    /// <summary>Kilometres in a straight line over the surface of the earth.</summary>
    public static double Straight((double Latitude, double Longitude) a, (double Latitude, double Longitude) b)
    {
        static double R(double degrees) => degrees * Math.PI / 180;
        var (x, y) = (Math.Sin(R(b.Latitude - a.Latitude) / 2), Math.Sin(R(b.Longitude - a.Longitude) / 2));
        return 12742 * Math.Asin(Math.Sqrt(x * x + Math.Cos(R(a.Latitude)) * Math.Cos(R(b.Latitude)) * y * y));
    }
}
