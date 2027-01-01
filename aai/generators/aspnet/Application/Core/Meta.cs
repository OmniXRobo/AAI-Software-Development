namespace Application.Core;

/// <summary>What the user interface needs, with only the parts this person may use.</summary>
public static class Meta
{
    public static object For(Database db, Person person)
    {
        var all = Definition.All;
        var access = new Access(db, person);
        var entities = all.Entities.Where(e => person.Has(e.Value.Access["read"])).ToDictionary(e => e.Key, e => Entity(access, person, e.Value));
        return new
        {
            all.Name, all.NameAr, all.Languages, all.Currency, all.Timezone,
            person = new { person.Id, person.Username, person.Name, person.Admin, person.MustChange, person.Org, person.Roles },
            roles = person.Admin ? all.Roles.ToDictionary(r => r.Key, r => (object)new { r.Value.Label, r.Value.LabelAr, r.Value.Closed }) : [],
            modules = all.Modules.Select(m => m with { Entities = m.Entities.Where(entities.ContainsKey).ToList() }).Where(m => m.Entities.Count > 0).ToList(),
            entities, limited = all.DataLimits is not null, codes = all.Codes == true, has_code = Codes.Has(db, person), manual = Manual.On, rights = person.Admin && all.Rights is not null, settings = all.Settings is not null && Preferences.May(person, "read"),
            defects = all.Defects is null ? null : new { see = Defects.May(person, "see") },
            assistant = Assistant.May(person, "use") || Assistant.May(person, "see") ? new { entity = all.Assistant!.Prepare.As?.Entity ?? all.Assistant.Prepare.Entity, all.Assistant.Name, all.Assistant.NameAr, all.Assistant.Avatar, all.Assistant.Voice, hears = Voice.Hears, speaks = Voice.Speaks, use = Assistant.May(person, "use"), see = Assistant.May(person, "see"), all.Assistant.Examples } : null,
            exports = new[] { "xlsx" }.Concat(all.Exports ?? []).ToList(),
            alerts = all.Alerts is not null, report_filters = (all.ReportFilters ?? []).Where(f => entities.ContainsKey(f.Split('.')[0]) && (f.Split('.') is not [var of, var own] || own.StartsWith("sys_", StringComparison.Ordinal) || access.Readable(all.Entities[of].Fields[own]))).ToList(),
            dashboards = (all.Dashboards ?? []).Where(d => person.Has(d.Roles)).Select(d => new { d.Key, d.Label, d.LabelAr, d.About, d.Facts, show = (d.Show ?? []).Where(s => person.Has(Definition.Of(s.Entity).Access["read"])).ToList() }).ToList(),
            compose = (all.Compose ?? []).Where(x => entities.ContainsKey(x.Key)).ToDictionary(x => x.Key, x => x.Value), desks = (all.Desks ?? []).Where(d => entities.ContainsKey(d.Entity) && person.Has(d.Roles)).Select(d => Desk(person, d)).ToList(),
            compare = (all.Compare ?? []).Where(x => entities.ContainsKey(x.Entity) && entities.ContainsKey(x.Lines)).ToList(), map = all.Map is { } m && person.Has(m.Roles) && entities.ContainsKey(m.Entity) ? new { m.Label, m.LabelAr, m.Entity, m.Station, legs = m.Legs.Entity, m.Legs.Link, m.Legs.From, m.Legs.To, m.Legs.Distance, tiles = Environment.GetEnvironmentVariable("MAP_TILES") ?? "", credit = Environment.GetEnvironmentVariable("MAP_CREDIT") ?? "" } : null,
            library = Library.On,
            reports = all.Reports.Where(r => person.Has(r.Value.Roles) && entities.ContainsKey(r.Value.Entity)).ToDictionary(r => r.Key, r => (object)new
            {
                r.Value.Label, r.Value.LabelAr, r.Value.Entity, r.Value.GroupBy, r.Value.Measure, r.Value.Field, r.Value.Chart, r.Value.Dashboard, columns = r.Value.Columns ?? [], r.Value.Sort, r.Value.Descending,
                r.Value.On, r.Value.By, r.Value.Period, r.Value.Momentary,
            }),
        };
    }

    private static object Desk(Person person, Desk d) => new
    {
        d.Key, d.Label, d.LabelAr, d.Icon, d.Note, d.NoteAr, d.Group, d.GroupAr, d.Entity, d.Columns, d.Actions, d.Facts, d.Above, d.Compare, d.Map, show = d.Show.Where(s => person.Has(Definition.Of(s.Entity).Access["read"])).ToList(),
        record = d.Record is { } r && person.Has(Definition.Of(r.Entity).Access["create"]) ? r : null,
    };

    private static object Entity(Access access, Person person, Entity e)
    {
        var fields = e.Fields.Where(f => access.Readable(f.Value)).ToDictionary(f => f.Key, f => (object)new
        {
            f.Value.Type, f.Value.Label, f.Value.LabelAr, f.Value.Help, f.Value.HelpAr, f.Value.Required, f.Value.Length, f.Value.Min, f.Value.Max, f.Value.Precision, f.Value.Scale,
            f.Value.Values, f.Value.Default, f.Value.To, f.Value.Cascade, f.Value.FilterBy, period = f.Value.Period ?? [], rollup = f.Value.Rollup is { } sum ? new { sum.Entity, sum.Field, sum.Fn } : null, f.Value.Compute, f.Value.After, f.Value.Format, writable = access.Writable(f.Value),
        });
        List<string> Seen(List<string> names) => names.Where(fields.ContainsKey).ToList();
        return new
        {
            e.Label, e.LabelAr, e.Plural, e.PluralAr, e.Number, attachments = e.Attachments && (e.AttachmentRoles is null || person.Has(e.AttachmentRoles)), e.Children, e.Copies, calendar = e.Available is not null, title = Seen(e.Title), title_ar = e.TitleAr is { } arabic ? Seen(arabic) : null, fields,
            can = e.Access.ToDictionary(a => a.Key, a => person.Has(a.Value)),
            screen = e.Screen with { Columns = Seen(e.Screen.Columns), Sections = e.Screen.Sections.Select(s => s with { Fields = Seen(s.Fields) }).Where(s => s.Fields.Count > 0).ToList() },
            workflow = e.Workflow is null ? null : new
            {
                e.Workflow.States, transitions = e.Workflow.Transitions.ToDictionary(t => t.Key, t => (object)new
                {
                    t.Value.Label, t.Value.LabelAr, t.Value.From, t.Value.To, t.Value.Comment, t.Value.Approvals, code = e.Steps?.GetValueOrDefault(t.Key)?.Code == true,
                    fields = Seen(e.Steps?.GetValueOrDefault(t.Key)?.Fields ?? []), required = e.Steps?.GetValueOrDefault(t.Key)?.Required ?? [],
                }),
            },
        };
    }
}
