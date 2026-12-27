<?php

declare(strict_types=1);

namespace App\Core;

use App\Custom\Hooks;
use App\Rules\Refused;
use App\Rules\RuleBook;
use App\Rules\RuleRuntime;
use App\Rules\Workflow;
use Illuminate\Database\Eloquent\Builder;
use Illuminate\Database\Eloquent\Model;
use Illuminate\Database\UniqueConstraintViolationException;
use Illuminate\Support\Facades\DB;

/** Reads and changes the records of every entity. Every change goes through here: permission, checks, rules, totals and audit in one transaction. */
final class Records
{
    private const KIND = ['integer' => 'number', 'decimal' => 'number', 'text' => 'text', 'boolean' => 'boolean', 'date' => 'date', 'datetime' => 'datetime',
        'reference' => 'number'];

    private const SAID = ['unknown' => 'This action does not exist.', 'waiting' => 'The record waits for an approval.',
        'wrong_state' => 'Not possible in this state.', 'not_permitted' => 'Your role does not permit this.',
        'same_person' => 'Another person must do this.', 'comment' => 'Write a comment.', 'condition' => 'The condition for this step is not met.',
        'input' => 'A needed value is missing.', 'nothing_pending' => 'Nothing waits for an approval.', 'already' => 'You have already approved.'];

    private Access $access;
    /** @var array<string, array<int, string>> */
    private array $titles = [];

    /** @var array<string, string> the names of records that are part of another title */
    private array $parts = [];

    public function __construct(private Person $person)
    {
        $this->access = new Access($person);
    }

    // --- values -------------------------------------------------------------------------------------------------------------
    /** A value as the application keeps it: decimals as text without rounding, times as 2026-12-24T09:30:00. @param array<string, mixed> $f */
    public static function value(array $f, mixed $v): mixed
    {
        if ($v === null || $v === '') {
            return null;
        }
        if ($f['type'] === 'boolean' && !is_string($v)) {
            return (bool) $v;
        }
        $text = RuleRuntime::canonical(self::KIND[$f['type']], $f['type'] === 'text' && is_scalar($v) ? (string) $v : $v);
        return match ($f['type']) {
            'boolean' => $text === 'true',
            'integer', 'reference' => preg_match('/^-?[0-9]{1,18}$/D', (string) $text) ? (int) $text : throw new \InvalidArgumentException('integer'),
            default => $text,
        };
    }

    /** @param array<string, mixed> $f */
    private static function wrong(array $f, mixed $v): string
    {
        if ($v === null) {
            return $f['required'] ? 'required' : '';
        }
        if ($f['values'] && !in_array($v, array_map(fn ($x) => self::value($f, $x['value']), $f['values']), true)) {
            return 'not_allowed';
        }
        if ($f['type'] === 'text') {
            if (preg_match('/[\x00-\x08\x0b\x0c\x0e-\x1f]/', $v)) {
                return 'invalid';
            }
            return $f['length'] && mb_strlen($v) > $f['length'] ? 'too_long' : ($f['min'] !== null && mb_strlen($v) < $f['min'] ? 'too_short' : '');
        }
        if ($f['type'] === 'decimal') {
            [$whole, $rest] = [...explode('.', ltrim($v, '-')), ''];
            if (strlen($rest) > $f['scale'] || strlen($whole) > $f['precision'] - $f['scale']) {
                return 'invalid';
            }
        }
        if (in_array($f['type'], ['integer', 'decimal'], true)) {
            foreach (['min' => ['<', 'too_small'], 'max' => ['>', 'too_large']] as $limit => [$sign, $code]) {
                if ($f[$limit] !== null && RuleRuntime::test('number', (string) $v, $sign, [RuleRuntime::canonical('number', $f[$limit])])) {
                    return $code;
                }
            }
        }
        return '';
    }

    // --- reading ------------------------------------------------------------------------------------------------------------
    /** @return Builder<Model> */
    private static function model(string $entity): Builder
    {
        Definition::entity($entity);
        $class = 'App\\Models\\' . str_replace(' ', '', ucwords(str_replace('_', ' ', $entity)));
        return $class::query();
    }

    /** @return Builder<Model> */
    public function visible(string $entity, string $operation = 'read'): Builder
    {
        $this->access->require(Definition::entity($entity)['access'][$operation]);
        return $this->access->limit(self::model($entity), $entity, $operation);
    }

    private function row(string $entity, int $id, string $operation = 'read', bool $lock = false): Model
    {
        $e = Definition::entity($entity);
        if ($operation !== 'read' && !$this->person->has($e['access'][$operation])) {
            throw ApiError::forbidden();
        }
        $q = $this->access->limit(self::model($entity)->where('id', $id), $entity, $operation);
        $row = ($lock ? $q->lockForUpdate() : $q)->first();
        if (!$row && $operation !== 'read' && $this->access->limit(self::model($entity)->where('id', $id), $entity, 'read')->exists()) {
            throw ApiError::forbidden('You may see this record but not change it.');
        }
        return $row ?? throw ApiError::notFound();
    }

    /** @param Builder<Model> $q @param list<mixed> $conditions */
    private function filter(Builder $q, string $entity, array $conditions): void
    {
        $e = Definition::entity($entity);
        foreach ($conditions as $c) {
            $name = is_array($c) ? ($c['field'] ?? '') : '';
            $op = is_array($c) ? ($c['op'] ?? '') : '';
            $f = $name === 'sys_state' && $e['workflow'] ? ['type' => 'text', 'read_roles' => ['*']] : ($e['fields'][$name] ?? null);
            if (!$f || !in_array($op, ['=', '!=', '<', '<=', '>', '>=', 'in', 'is_empty', 'is_not_empty', 'contains'], true)) {
                throw new ApiError(400, 'filter', 'This filter is not known.');
            }
            if (!$this->access->readable($f)) {
                throw ApiError::forbidden('You may not see this field.');
            }
            $value = $c['value'] ?? null;
            if ($op === 'contains') {
                Query::contains($q, $name, (string) $value);
                continue;
            }
            try {
                $value = $op === 'in' ? array_map(fn ($v) => self::value($f, $v), array_values((array) $value)) : self::value($f, $value);
            } catch (\InvalidArgumentException) {
                throw new ApiError(400, 'filter', 'The value of this filter is not valid.');
            }
            Query::condition($q, ['field' => $name, 'op' => $op, 'value' => self::stored($f, $value)], $this->person);
        }
    }

    /** @param array<string, mixed> $f */
    private static function stored(array $f, mixed $v): mixed
    {
        return $f['type'] === 'datetime' && is_string($v) ? str_replace('T', ' ', $v) : $v;
    }

    /** @param array<string, mixed> $ask @return Builder<Model> */
    private function asked(string $entity, array $ask): Builder
    {
        $e = Definition::entity($entity);
        $q = $this->visible($entity);
        $this->filter($q, $entity, $ask['filter'] ?? []);
        if (($text = trim((string) ($ask['q'] ?? ''))) !== '') {
            $q->where(function (Builder $any) use ($e, $text): void {
                $any->whereRaw('1 = 0');
                foreach ($e['fields'] as $n => $f) {
                    if ($f['type'] === 'text' && $this->access->readable($f)) {
                        Query::contains($any, $n, $text, 'or');
                    }
                }
                if ($e['number']) {
                    Query::contains($any, 'sys_number', $text, 'or');
                }
            });
        }
        $sort = (string) ($ask['sort'] ?? '') ?: $e['screen']['sort'];
        $down = ($ask['dir'] ?? '') === '' ? $e['screen']['descending'] : $ask['dir'] === 'desc';
        if ($sort && !in_array($sort, ['id', 'sys_state', 'sys_number', 'sys_updated_at'], true)
            && !(isset($e['fields'][$sort]) && $this->access->readable($e['fields'][$sort]))) {
            throw new ApiError(400, 'sort', 'It is not possible to sort by this field.');
        }
        if ($sort === 'sys_number' && !$e['number']) {
            $sort = 'id';
        }
        if ($sort && $sort !== 'id') {
            $q->orderBy($sort, $down ? 'desc' : 'asc');
        }
        return $q->orderBy('id', $down ? 'desc' : 'asc');
    }

    /** @param array<string, mixed> $ask @return array<string, mixed> */
    public function list(string $entity, array $ask): array
    {
        $q = $this->asked($entity, $ask);
        $size = max(1, min(200, (int) ($ask['size'] ?? 25)));
        $page = max(1, (int) ($ask['page'] ?? 1));
        $total = $q->count();
        $rows = $q->offset(($page - 1) * $size)->limit($size)->get();
        return ['items' => $this->shown($entity, $rows->all()), 'total' => $total, 'page' => $page, 'size' => $size];
    }

    /** @param list<Model> $rows @return list<array<string, mixed>> */
    private function shown(string $entity, array $rows): array
    {
        $e = Definition::entity($entity);
        foreach ($e['fields'] as $n => $f) {
            if ($f['type'] === 'reference' && $this->access->readable($f)) {
                $this->title($f['to'], array_map(fn (Model $r) => $r->getAttribute($n), $rows));
            }
        }
        return array_map(function (Model $r) use ($e): array {
            $values = $labels = [];
            foreach ($e['fields'] as $n => $f) {
                if (!$this->access->readable($f)) {
                    continue;
                }
                $values[$n] = self::value($f, $r->getAttribute($n));
                if ($f['type'] === 'reference' && $values[$n] !== null) {
                    $labels[$n] = $this->titles[$f['to']][$values[$n]] ?? '';
                }
            }
            return ['id' => (int) $r->id, 'version' => (int) $r->sys_version, 'number' => $r->getAttribute('sys_number') ?? '', 'state' => $r->sys_state ?? '',
                'updated_at' => str_replace(' ', 'T', $r->sys_updated_at), 'updated_by' => $r->sys_updated_by,
                'reverses' => $r->sys_reverses === null ? null : (int) $r->sys_reverses, 'values' => (object) $values, 'labels' => (object) $labels];
        }, $rows);
    }

    /** The titles of records others refer to. Only the title: a reference that a person may read shows its name. @param list<mixed> $ids */
    private function title(string $entity, array $ids): void
    {
        $e = Definition::entity($entity);
        $this->titles[$entity] ??= [];
        $new = array_values(array_unique(array_diff(array_filter($ids), array_keys($this->titles[$entity]))));
        foreach ($new ? self::model($entity)->whereIn('id', $new)->get() : [] as $r) {
            $this->titles[$entity][(int) $r->id] = $this->named($e, $r);
        }
    }

    /** @param array<string, mixed> $e */
    private function named(array $e, Model $r, bool $deep = true): string
    {
        $parts = $e['number'] ? [$r->sys_number] : [];
        foreach ($e['title'] as $n) {
            [$f, $v] = [$e['fields'][$n], (string) $r->getAttribute($n)];
            if (!$this->access->readable($f)) {
                continue;
            }
            // A reference gives the name of its record, but not again of those behind it.
            if ($f['type'] === 'reference' && $v !== '') {
                $v = !$deep ? '' : $this->parts["{$f['to']} $v"] ??= ($to = self::model($f['to'])->whereKey((int) $v)->first()) ? $this->named(Definition::entity($f['to']), $to, false) : '';
            }
            $parts[] = $v;
        }
        return implode(' ', array_filter($parts)) ?: '#' . $r->id;
    }

    /** @return array<string, mixed> */
    public function get(string $entity, int $id): array
    {
        $e = Definition::entity($entity);
        $row = $this->row($entity, $id);
        $may = fn (string $op): bool => $this->person->has($e['access'][$op])
            && $this->access->limit(self::model($entity)->where('id', $id), $entity, $op)->exists();
        $locked = $this->locked($entity, $row);
        $flow = $this->flow($row);
        return $this->shown($entity, [$row])[0] + ['can' => ['update' => !$locked && $may('update'), 'delete' => !$locked && $may('delete'),
            'actions' => $this->actions($entity, $row), 'reverse' => $this->reversible($entity, $row)],
            'pending' => $flow['pending'] ?? null, 'history' => $flow['history'] ?? []];
    }

    /** The record after an own change. Whoever may not see it any more, such as a substitute after the decision, learns only its state. @return array<string, mixed> */
    private function after(string $entity, int $id): array
    {
        if ($this->access->limit(self::model($entity)->where('id', $id), $entity, 'read')->exists()) {
            return $this->get($entity, $id);
        }
        $row = self::model($entity)->where('id', $id)->firstOrFail();
        return ['id' => $id, 'version' => (int) $row->sys_version, 'number' => $row->getAttribute('sys_number') ?? '', 'state' => $row->sys_state ?? '', 'hidden' => true];
    }

    /** @return ?array<string, mixed> */
    private function flow(Model $row): ?array
    {
        return $row->sys_flow === null ? null : json_decode($row->sys_flow, true, 32, JSON_THROW_ON_ERROR);
    }

    private function locked(string $entity, Model $row): bool
    {
        return in_array($row->sys_state, Definition::entity($entity)['locked_states'], true) || !empty($this->flow($row)['pending']) || $row->sys_reverses !== null;
    }

    /** What this person can do next. A condition is only tested when the action is tried. @return list<string> */
    private function actions(string $entity, Model $row): array
    {
        $e = Definition::entity($entity);
        $flow = $this->flow($row);
        if (!$flow || $row->sys_reverses !== null) {
            return [];
        }
        if ($p = $flow['pending']) {
            if ($p['by'] === $this->person->username) {
                return ['withdraw'];
            }
            return $this->waitsForMe($row) ? ['approve', 'reject', 'delegate'] : [];
        }
        return array_keys(array_filter($e['workflow']['transitions'],
            fn (array $t): bool => in_array($row->sys_state, $t['from'], true) && $this->person->has($t['roles'])));
    }

    private function waitsForMe(Model $row): bool
    {
        $names = ["user:{$this->person->username}", ...array_map(fn ($r) => "role:$r", $this->person->roles)];
        return array_intersect(explode('|', (string) $row->sys_waiting), $names) !== [];
    }

    // --- choices, reports and work ------------------------------------------------------------------------------------------
    /** The choices of a reference field. Fields it depends on must have a value first. @param array<string, mixed> $parents @return list<array<string, mixed>> */
    public function options(string $entity, string $field, array $parents, string $text): array
    {
        $e = Definition::entity($entity);
        $f = $e['fields'][$field] ?? null;
        if (!$f || $f['type'] !== 'reference' || !$this->access->readable($f)) {
            throw ApiError::notFound();
        }
        $this->access->require([...$e['access']['create'], ...$e['access']['update'], ...$e['access']['read']]);
        $to = Definition::entity($f['to']);
        $q = $this->visible($f['to']);
        foreach ($f['filter_by'] as $parent => $target) {
            if (!is_numeric($parents[$parent] ?? null)) {
                return [];
            }
            $q->where($target, (int) $parents[$parent]);
        }
        foreach ($f['choices'] as $c) {
            Query::condition($q, $c, $this->person);
        }
        if (trim($text) !== '') {
            $q->where(function (Builder $any) use ($to, $text): void {
                $any->whereRaw('1 = 0');
                if ($to['number']) {
                    Query::contains($any, 'sys_number', trim($text), 'or');
                }
                foreach ($to['title'] as $n) {
                    if ($to['fields'][$n]['type'] === 'text' && $this->access->readable($to['fields'][$n])) {
                        Query::contains($any, $n, trim($text), 'or');
                    }
                }
            });
        }
        return $q->orderBy($f['sort'] ?: $to['title'][0], $f['descending'] ? 'desc' : 'asc')->orderBy('id')->limit(100)->get()->map(fn (Model $r) => ['id' => (int) $r->id, 'label' => $this->named($to, $r)])->all();
    }

    /** @return array<string, mixed> */
    public function report(string $key): array
    {
        $r = Definition::all()['reports'][$key] ?? throw ApiError::notFound();
        $this->access->require($r['roles']);
        $e = Definition::entity($r['entity']);
        foreach (array_filter([$r['group_by'], $r['field']]) as $n) {
            if ($n !== 'sys_state' && !$this->access->readable($e['fields'][$n])) {
                throw ApiError::forbidden('You may not see a field of this report.');
            }
        }
        $q = $this->visible($r['entity']);
        foreach ($r['where'] as $c) {
            Query::condition($q, $c, $this->person);
        }
        $q = $q->toBase();
        $column = $r['field'] ? $q->getGrammar()->wrap($r['field']) : '*';
        $what = ['count' => 'count', 'sum' => 'sum', 'average' => 'avg', 'minimum' => 'min', 'maximum' => 'max'][$r['measure']];
        $number = fn (mixed $v): string => (string) RuleRuntime::canonical('number', is_float($v) || (is_string($v) && strlen($v) > 25) ? round((float) $v, 4) : ($v ?? 0));
        if (!$r['group_by']) {
            return ['key' => $key, 'rows' => [['group' => null, 'label' => '', 'value' => $number($q->selectRaw("$what($column) as value")->value('value'))]]];
        }
        $rows = $q->selectRaw($q->getGrammar()->wrap($r['group_by']) . " as part, $what($column) as value")->groupBy($r['group_by'])->orderBy($r['group_by'])->limit(500)->get();
        $f = $e['fields'][$r['group_by']] ?? ['type' => 'text'];
        if ($f['type'] === 'reference') {
            $this->title($f['to'], $rows->pluck('part')->all());
        }
        return ['key' => $key, 'rows' => $rows->map(fn ($x) => ['group' => self::value($f, $x->part), 'value' => $number($x->value),
            'label' => $f['type'] === 'reference' ? ($this->titles[$f['to']][$x->part] ?? '') : (string) self::value($f, $x->part)])->all()];
    }

    /** Records that wait for a decision of this person. @return list<array<string, mixed>> */
    public function tasks(): array
    {
        $out = [];
        foreach (Definition::all()['entities'] as $name => $e) {
            if (!$e['workflow']) {
                continue;
            }
            $q = $this->access->limit(self::model($name), $name, 'read')->whereNotNull('sys_waiting')->where(function (Builder $any): void {
                Query::contains($any, 'sys_waiting', "|user:{$this->person->username}|");
                foreach ($this->person->roles as $role) {
                    Query::contains($any, 'sys_waiting', "|role:$role|", 'or');
                }
            });
            foreach ($q->orderBy('id')->limit(100)->get() as $r) {
                $p = $this->flow($r)['pending'];
                if ($p['by'] !== $this->person->username) {
                    $out[] = ['entity' => $name, 'id' => (int) $r->id, 'title' => $this->named($e, $r), 'action' => $p['action'], 'by' => $p['by'], 'since' => $p['at']];
                }
            }
        }
        return $out;
    }

    /** @return list<array<string, mixed>> */
    public function audit(string $entity, int $id): array
    {
        $this->row($entity, $id);
        $e = Definition::entity($entity);
        return DB::table('sys_audit')->where('entity', $entity)->where('record_id', $id)->orderByDesc('id')->limit(500)->get()->map(function ($a) use ($e): array {
            $changes = array_filter(json_decode($a->changes, true), fn ($n) => !isset($e['fields'][$n]) || $this->access->readable($e['fields'][$n]), ARRAY_FILTER_USE_KEY);
            return ['at' => str_replace(' ', 'T', $a->at), 'username' => $a->username, 'action' => $a->action, 'changes' => (object) $changes];
        })->all();
    }

    // --- changing -----------------------------------------------------------------------------------------------------------
    /** @param array<string, mixed> $input @return array<string, mixed> */
    public function create(string $entity, array $input): array
    {
        $this->access->require(Definition::entity($entity)['access']['create']);
        return $this->guarded(function () use ($entity, $input): array {
            [$id, $warnings] = $this->insert($entity, $input);
            return $this->after($entity, $id) + ['warnings' => $warnings];
        });
    }

    /** @param array<string, mixed> $input @return array{int, list<array<string, string>>} */
    private function insert(string $entity, array $input): array
    {
        $e = Definition::entity($entity);
        $row = [];
        foreach ($e['fields'] as $n => $f) {
            $row[$n] = self::value($f, $f['default']);
        }
        [$row, $warnings] = $this->checked($entity, $row, $input, null, 'create');
        $now = Definition::now();
        $org = $this->person->org;
        foreach ($e['fields'] as $n => $f) {  // a line belongs to whoever has the record above it
            if ($f['cascade'] && $row[$n] !== null) {
                $above = self::model($f['to'])->where('id', $row[$n])->lockForUpdate()->firstOrFail();
                $this->row($f['to'], (int) $row[$n], 'update');
                if ($this->locked($f['to'], $above)) {
                    throw new ApiError(409, 'locked', 'The record above is closed for changes.');
                }
                $org = $above->sys_org;
            }
        }
        $row += ['sys_version' => 1, 'sys_owner' => $this->person->id, 'sys_org' => $org, 'sys_created_at' => $now, 'sys_updated_at' => $now,
            'sys_updated_by' => $this->person->username];
        if ($e['number']) {
            $row['sys_number'] = $this->number($e['number']);
        }
        if ($flow = RuleBook::workflow($entity)) {
            $row = $this->placed($row, $flow->start($this->person->username, str_replace(' ', 'T', $now)), $entity);
        }
        $id = (int) self::model($entity)->insertGetId($this->database($entity, $row));
        $this->done($entity, $id, 'create', [], $row);
        return [$id, $warnings];
    }

    /** @param array<string, mixed> $input @return array<string, mixed> */
    public function update(string $entity, int $id, int $version, array $input): array
    {
        return $this->guarded(function () use ($entity, $id, $version, $input): array {
            $old = $this->open($entity, $id, $version, 'update');
            $before = $this->plain($entity, $old);
            [$row, $warnings] = $this->checked($entity, $before, $input, $id, 'update');
            $this->store($entity, $id, $row, $version);
            $this->done($entity, $id, 'update', $before, $row);
            return $this->after($entity, $id) + ['warnings' => $warnings];
        });
    }

    public function delete(string $entity, int $id, int $version): void
    {
        $this->guarded(function () use ($entity, $id, $version): array {
            $old = $this->open($entity, $id, $version, 'delete');
            $before = $this->plain($entity, $old);
            $this->judge($entity, $before, 'delete');
            foreach (Definition::entity($entity)['children'] as $c) {
                foreach (self::model($c['entity'])->where($c['field'], $id)->pluck('id') as $child) {
                    $this->audited($c['entity'], (int) $child, 'delete', ['with' => [null, "$entity $id"]]);
                }
            }
            self::model($entity)->where('id', $id)->delete();
            $this->done($entity, $id, 'delete', $before, []);
            return [];
        });
    }

    private function open(string $entity, int $id, int $version, string $operation): Model
    {
        $row = $this->row($entity, $id, $operation, true);
        if ((int) $row->sys_version !== $version) {
            throw new ApiError(409, 'conflict', 'Somebody else has changed this record. Open it again.');
        }
        $above = false;
        foreach (Definition::entity($entity)['fields'] as $n => $f) {
            if ($f['cascade'] && $row->getAttribute($n) !== null) {
                $above = $above || $this->locked($f['to'], self::model($f['to'])->where('id', $row->getAttribute($n))->lockForUpdate()->firstOrFail());
            }
        }
        if ($above || $this->locked($entity, $row)) {
            throw new ApiError(409, 'locked', 'This record is closed for changes.');
        }
        return $row;
    }

    /** @return array<string, mixed> */
    private function plain(string $entity, Model $row): array
    {
        $out = [];
        foreach (Definition::entity($entity)['fields'] as $n => $f) {
            $out[$n] = self::value($f, $row->getAttribute($n));
        }
        return $out;
    }

    /** @param array<string, mixed> $row @return array<string, mixed> */
    private function database(string $entity, array $row): array
    {
        foreach (Definition::entity($entity)['fields'] as $n => $f) {
            if (array_key_exists($n, $row)) {
                $row[$n] = self::stored($f, $row[$n]);
            }
        }
        return $row;
    }

    /** @param array<string, mixed> $row */
    private function store(string $entity, int $id, array $row, int $version): void
    {
        $changed = self::model($entity)->where('id', $id)->where('sys_version', $version)->update($this->database($entity, $row)
            + ['sys_version' => $version + 1, 'sys_updated_at' => Definition::now(), 'sys_updated_by' => $this->person->username]);
        if ($changed !== 1) {
            throw new ApiError(409, 'conflict', 'Somebody else has changed this record. Open it again.');
        }
    }

    /**
     * The record with the new input: every value checked, dependent lists compared, worked-out values filled in, rules asked.
     *
     * @param array<string, mixed> $row @param array<string, mixed> $input @return array{array<string, mixed>, list<array<string, string>>}
     */
    private function checked(string $entity, array $row, array $input, ?int $id, string $trigger): array
    {
        $e = Definition::entity($entity);
        $before = $row;
        $errors = [];
        foreach ($input as $n => $v) {
            $f = $e['fields'][$n] ?? null;
            if (!$f) {
                $errors[$n] = 'unknown';
            } elseif (!$this->access->writable($f)) {
                $errors[$n] = 'not_permitted';
            } else {
                try {
                    $row[$n] = self::value($f, $v);
                } catch (\InvalidArgumentException) {
                    $errors[$n] = 'invalid';
                }
            }
        }
        if (!$errors) {
            $row = Hooks::beforeSave($entity, $this->worked($entity, $row), $this->person);
            foreach ($e['fields'] as $n => $f) {
                if ($code = self::wrong($f, $row[$n])) {
                    $errors[$n] = $code;
                } elseif ($f['type'] === 'reference' && $row[$n] !== null && ($id === null || $row !== $before)) {
                    if ($code = $this->choice($f, $row, $n, $before[$n] === $row[$n] && $id !== null)) {
                        $errors[$n] = $code;
                    }
                }
            }
        }
        $groups = [...$e['unique'], ...array_map(fn ($n) => [$n], array_keys(array_filter($e['fields'], fn ($f) => $f['unique'])))];
        foreach ($errors ? [] : $groups as $group) {
            $q = self::model($entity)->when($id !== null, fn (Builder $q) => $q->where('id', '<>', $id));
            foreach ($group as $n) {
                $q->where($n, self::stored($e['fields'][$n], $row[$n]));
            }
            if (!in_array(null, array_map(fn ($n) => $row[$n], $group), true) && $q->exists()) {
                $errors[$group[count($group) - 1]] = 'duplicate';
            }
        }
        if ($errors) {
            throw new ApiError(422, 'validation', 'Some values are not valid.', $errors);
        }
        [$values, $warnings] = $this->judge($entity, $row, $trigger);
        foreach ($values as $n => $v) {
            $row[$n] = self::value($e['fields'][$n], $v);
        }
        $row = $this->worked($entity, $row);
        $errors = array_filter(array_map(fn ($n) => self::wrong($e['fields'][$n], $row[$n]), array_combine(array_keys($row), array_keys($row))));
        if ($errors) {
            throw new ApiError(422, 'validation', 'A rule gives a value that is not valid.', $errors);
        }
        return [$row, $warnings];
    }

    /** @param array<string, mixed> $f @param array<string, mixed> $row */
    private function choice(array $f, array $row, string $name, bool $same): string
    {
        $q = $same ? self::model($f['to']) : $this->visible($f['to']);
        foreach ($same ? [] : $f['choices'] as $c) {  // a choice of earlier stays valid until it is changed
            Query::condition($q, $c, $this->person);
        }
        $target = $q->where('id', $row[$name])->first();
        if (!$target) {
            return 'not_found';
        }
        foreach ($f['filter_by'] as $parent => $link) {
            if ((int) $target->getAttribute($link) !== $row[$parent]) {
                return 'dependent';
            }
        }
        return '';
    }

    /** @param array<string, mixed> $row @return array<string, mixed> */
    private function worked(string $entity, array $row): array
    {
        $fields = Definition::entity($entity)['fields'];
        for ($i = 0; $i < count($fields); $i++) {  // a value can be worked out from another one
            $last = $row;
            foreach ($fields as $n => $f) {
                if (!$f['compute']) {
                    continue;
                }
                $parts = array_map(fn ($p) => $row[$p] === null ? null : (string) $row[$p], $f['compute']['fields']);
                if (in_array(null, $parts, true)) {
                    $row[$n] = null;
                    continue;
                }
                $sum = array_shift($parts);
                foreach ($parts as $p) {
                    $sum = match ($f['compute']['op']) {
                        'multiply' => bcmul($sum, $p, 12), 'add' => bcadd($sum, $p, 12), 'subtract' => bcsub($sum, $p, 12)
                    };
                }
                $row[$n] = self::value($f, self::rounded($sum, $f['scale']));
            }
            if ($row === $last) {
                break;
            }
        }
        return $row;
    }

    /** Half away from zero, as people round. */
    private static function rounded(string $n, int $scale): string
    {
        $half = '0.' . str_repeat('0', $scale) . '5';
        return (string) RuleRuntime::canonical('number', str_starts_with($n, '-') ? bcsub($n, $half, $scale) : bcadd($n, $half, $scale));
    }

    /** @param array<string, mixed> $row @return array{array<string, ?string>, list<array<string, string>>} */
    private function judge(string $entity, array $row, string $trigger, bool $approved = false): array
    {
        $e = Definition::entity($entity);
        if (!$e['rules']) {
            return [[], []];
        }
        $r = RuleBook::decide($entity, $row + $this->sources($entity, $row), $trigger, $this->person->roles, Definition::today());
        if ($r['outcome'] === 'invalid_input') {
            throw new ApiError(422, 'validation', 'A rule needs more values.', [], $r['problems']);
        }
        if ($r['outcome'] === 'deny' || ($r['outcome'] === 'require_approval' && !$approved && !in_array($trigger, ['create', 'update'], true))) {
            throw new ApiError(422, 'rule', $r['reasons'][0]['message'] ?: 'A business rule does not permit this.', [], array_column($r['reasons'], 'message'));
        }
        return [$r['values'], $r['outcome'] === 'require_approval' ? [...$r['warnings'], ...$r['reasons']] : $r['warnings']];
    }

    /** Values that rules read from the records this one refers to. @param array<string, mixed> $row @return array<string, mixed> */
    private function sources(string $entity, array $row): array
    {
        $e = Definition::entity($entity);
        $out = $found = [];
        foreach ($e['sources'] as $name => $place) {
            [$link, $field] = explode('.', $place);
            $to = $e['fields'][$link]['to'];
            $found[$link] ??= $row[$link] === null ? null : self::model($to)->where('id', $row[$link])->first();
            $out[$name] = $found[$link] ? self::value(Definition::entity($to)['fields'][$field], $found[$link]->getAttribute($field)) : null;
        }
        return $out;
    }

    private function number(string $series): string
    {
        $name = $series . '-' . substr(Definition::today(), 0, 4);
        DB::table('sys_numbers')->insertOrIgnore(['series' => $name, 'last_number' => 0]);
        DB::table('sys_numbers')->where('series', $name)->increment('last_number');
        return sprintf('%s-%05d', $name, DB::table('sys_numbers')->where('series', $name)->value('last_number'));
    }

    // --- workflow -----------------------------------------------------------------------------------------------------------
    /** @param array<string, mixed> $row @param array<string, mixed> $flow @return array<string, mixed> */
    private function placed(array $row, array $flow, string $entity): array
    {
        $names = [];
        if ($p = $flow['pending']) {
            $t = RuleBook::workflow($entity)?->transition($p['action']);
            $open = array_values(array_filter($p['steps'], fn ($s) => count($s['given']) < $s['need']));
            foreach ($t['parallel'] ? $open : array_slice($open, 0, 1) as $s) {
                array_push($names, "role:{$s['role']}", ...array_map(fn ($d) => "user:$d", $s['delegates']));
            }
            if ($p['escalated']) {
                $names[] = "role:{$t['escalate_to']}";
            }
        }
        return ['sys_state' => $flow['state'], 'sys_flow' => json_encode($flow, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE),
            'sys_waiting' => $names ? '|' . implode('|', array_unique($names)) . '|' : null] + $row;
    }

    /** @return array<string, mixed> */
    public function act(string $entity, int $id, string $action, int $version, string $comment, string $to): array
    {
        return $this->guarded(function () use ($entity, $id, $action, $version, $comment, $to): array {
            $row = $this->row($entity, $id, 'read', true);
            $workflow = RuleBook::workflow($entity) ?? throw ApiError::notFound();
            if ((int) $row->sys_version !== $version) {
                throw new ApiError(409, 'conflict', 'Somebody else has changed this record. Open it again.');
            }
            if ($row->sys_reverses !== null) {
                throw new ApiError(409, 'locked', 'This record is closed for changes.');
            }
            if ($action === 'delegate' && !DB::table('sys_users')->where('username', $to)->where('active', true)->exists()) {
                throw new ApiError(422, 'validation', 'This person does not exist.', ['to' => 'not_found']);
            }
            $values = $this->plain($entity, $row);
            $flow = $this->flow($row) ?? $workflow->start($this->person->username, str_replace(' ', 'T', Definition::now()));
            $set = $warnings = [];
            if ($workflow->transition($action)) {
                [$set, $warnings] = $this->judge($entity, $values, $action, $workflow->transition($action)['steps'] !== []);
            }
            try {
                $next = $workflow->act($flow, $action, $this->person->username, $this->person->roles, $values + $this->sources($entity, $values), $comment,
                    str_replace(' ', 'T', Definition::now()), $to);
            } catch (Refused $e) {
                throw new ApiError(in_array($e->reason, ['not_permitted', 'same_person'], true) ? 403 : 409, $e->reason, self::SAID[$e->reason]);
            }
            foreach ($set as $n => $v) {
                $set[$n] = self::value(Definition::entity($entity)['fields'][$n], $v);
            }
            $this->store($entity, $id, $this->placed($set, $next, $entity), $version);
            $this->done($entity, $id, $action, ['sys_state' => $flow['state']] + $values, ['sys_state' => $next['state']] + $set + $values, $comment);
            return $this->after($entity, $id) + ['warnings' => $warnings];
        });
    }

    private function reversible(string $entity, Model $row): bool
    {
        $r = Definition::entity($entity)['reversal'];
        return $r && in_array($row->sys_state, $r['states'], true) && $row->sys_reverses === null && $this->person->has($r['roles'])
            && !self::model($entity)->where('sys_reverses', $row->id)->exists();
    }

    /** Corrects a posted record by a second one with the opposite amounts. The posted record itself never changes. @return array<string, mixed> */
    public function reverse(string $entity, int $id, string $comment): array
    {
        return $this->guarded(function () use ($entity, $id, $comment): array {
            $row = $this->row($entity, $id, 'read', true);
            if (!$this->reversible($entity, $row)) {
                throw new ApiError(409, 'not_reversible', 'This record cannot be reversed, or it is reversed already.');
            }
            if (trim($comment) === '') {
                throw new ApiError(409, 'comment', self::SAID['comment']);
            }
            $e = Definition::entity($entity);
            $now = Definition::now();
            $new = $this->plain($entity, $row);
            foreach ($e['reversal']['negate'] as $n) {
                $new[$n] = $new[$n] === null ? null : self::value($e['fields'][$n], RuleRuntime::shift('number', (string) $new[$n], '-1', '0'));
            }
            $new += ['sys_version' => 1, 'sys_owner' => $this->person->id, 'sys_org' => $row->sys_org, 'sys_created_at' => $now, 'sys_updated_at' => $now,
                'sys_updated_by' => $this->person->username, 'sys_state' => $row->sys_state, 'sys_reverses' => $id];
            if ($e['number']) {
                $new['sys_number'] = $this->number($e['number']);
            }
            $made = (int) self::model($entity)->insertGetId($this->database($entity, $new));
            $this->done($entity, $made, 'reverse', [], $new, $comment);
            $this->audited($entity, $id, 'reversed', ['by' => [null, $made]]);
            return $this->after($entity, $made);
        });
    }

    /** What happens when nobody acts in time: escalations, time limits, old sessions. Run it regularly. */
    public static function tick(): int
    {
        $count = 0;
        $now = Definition::now();
        foreach (Definition::all()['entities'] as $name => $e) {
            if (!$e['workflow']) {
                continue;
            }
            // Only a record that waits for a decision or stands in a state with a time limit can move by itself.
            $limited = array_keys(array_filter($e['workflow']['states'], fn (array $s): bool => $s['hours'] > 0));
            foreach (self::model($name)->where(fn ($q) => $q->whereNotNull('sys_waiting')->orWhereIn('sys_state', $limited))->orderBy('id')->pluck('id') as $id) {
                $count += Definition::transaction(function () use ($name, $id, $now): int {
                    $row = self::model($name)->where('id', $id)->lockForUpdate()->first();
                    if (!$row) {
                        return 0;
                    }
                    $self = new self(Person::load((int) $row->sys_owner) ?? throw new \LogicException('owner'));
                    $flow = $self->flow($row);
                    $next = RuleBook::workflow($name)?->tick($flow, str_replace(' ', 'T', $now));
                    if (!$next || count($next['history']) === count($flow['history'])) {
                        return 0;
                    }
                    self::model($name)->where('id', $id)->update($self->placed([], $next, $name)
                        + ['sys_version' => (int) $row->sys_version + 1, 'sys_updated_at' => $now, 'sys_updated_by' => 'system']);
                    $last = $next['history'][count($next['history']) - 1];
                    DB::table('sys_audit')->insert(['at' => $now, 'username' => 'system', 'entity' => $name, 'record_id' => $id, 'action' => $last['action'],
                        'changes' => json_encode(['sys_state' => [$flow['state'], $next['state']]])]);
                    return 1;
                });
            }
        }
        DB::table('sys_sessions')->where('expires', '<', $now)->delete();
        DB::table('sys_requests')->where('at', '<', gmdate('Y-m-d H:i:s', time() - 7 * 86400))->delete();
        return $count;
    }

    // --- after a change -----------------------------------------------------------------------------------------------------
    /** @param array<string, mixed> $before @param array<string, mixed> $after */
    private function done(string $entity, int $id, string $action, array $before, array $after, string $comment = ''): void
    {
        $e = Definition::entity($entity);
        $changes = $comment === '' ? [] : ['comment' => [null, $comment]];
        foreach (['sys_state', ...array_keys($e['fields'])] as $n) {
            [$old, $new] = [$before[$n] ?? null, $after[$n] ?? null];
            if ($old !== $new) {
                $changes[$n] = [$old, $new];
            }
        }
        $this->audited($entity, $id, $action, $changes);
        foreach ($e['totals'] as $t) {
            foreach (array_unique(array_filter([$before[$t['link']] ?? null, $after[$t['link']] ?? null])) as $above) {
                $this->total($t['entity'], (int) $above);
            }
        }
        foreach (Definition::all()['notifications'] as $note) {
            if ($note['event'] === "$entity.$action") {
                $this->notify($note, $entity, $id);
            }
        }
        Hooks::afterSave($entity, $id, $action, $this->person);
    }

    private function total(string $entity, int $id): void
    {
        $row = self::model($entity)->where('id', $id)->lockForUpdate()->first();
        if (!$row) {
            return;
        }
        $before = $after = $this->plain($entity, $row);
        foreach (Definition::entity($entity)['fields'] as $n => $f) {
            if ($r = $f['rollup']) {
                $values = self::model($r['entity'])->where($r['link'], $id)->pluck($r['fn'] === 'sum' ? $r['field'] : 'id');
                $sum = $r['fn'] === 'count' ? (string) $values->count() : $values->reduce(fn (string $s, $v) => bcadd($s, (string) RuleRuntime::canonical('number', $v ?? 0), 12), '0');
                $after[$n] = self::value($f, self::rounded($sum, $f['scale']));
            }
        }
        $after = $this->worked($entity, $after);
        if ($after === $before) {
            return;
        }
        foreach ($after as $n => $v) {
            if ($code = self::wrong(Definition::entity($entity)['fields'][$n], $v)) {
                throw new ApiError(422, 'validation', 'The total of the record above would not be valid.', [$n => $code]);
            }
        }
        $this->store($entity, $id, $after, (int) $row->sys_version);
        $this->done($entity, $id, 'total', $before, $after);
    }

    /** @param array<string, mixed> $changes */
    private function audited(string $entity, int $id, string $action, array $changes): void
    {
        DB::table('sys_audit')->insert(['at' => Definition::now(), 'username' => $this->person->username, 'entity' => $entity, 'record_id' => $id,
            'action' => $action, 'changes' => json_encode((object) $changes, JSON_THROW_ON_ERROR | JSON_UNESCAPED_UNICODE)]);
    }

    /** Everybody who has one of the roles and may see the record gets the message. @param array<string, mixed> $note */
    private function notify(array $note, string $entity, int $id): void
    {
        foreach (DB::table('sys_users')->where('active', true)->pluck('id') as $user) {
            $person = Person::load((int) $user);
            if (!$person || $person->id === $this->person->id || !$person->has($note['roles'])) {
                continue;
            }
            if ((new Access($person))->limit(self::model($entity)->where('id', $id), $entity, 'read')->exists()) {
                DB::table('sys_notes')->insert(['member' => $person->id, 'at' => Definition::now(), 'entity' => $entity, 'record_id' => $id,
                    'message' => $note['text'], 'message_ar' => $note['text_ar'], 'seen' => false]);
            }
        }
    }

    /** @template T @param \Closure(): T $work @return T */
    private function guarded(\Closure $work): mixed
    {
        try {
            return Definition::transaction($work);
        } catch (UniqueConstraintViolationException) {
            throw new ApiError(422, 'validation', 'The same record exists already.', [], ['duplicate']);
        } catch (\Illuminate\Database\QueryException $e) {
            if (str_starts_with((string) $e->getCode(), '23')) {
                throw new ApiError(409, 'in_use', 'Other records need this one, so it stays.');
            }
            throw $e;
        }
    }

    // --- tables as files ----------------------------------------------------------------------------------------------------
    /** @param array<string, mixed> $ask */
    public function export(string $entity, array $ask): string
    {
        $e = Definition::entity($entity);
        $names = array_keys(array_filter($e['fields'], fn ($f) => $this->access->readable($f)));
        $out = Csv::line(['id', ...($e['number'] ? ['number'] : []), ...($e['workflow'] ? ['state'] : []), ...$names]);
        foreach (array_chunk($this->asked($entity, $ask)->limit(50000)->get()->all(), 500) as $rows) {
            foreach ($this->shown($entity, $rows) as $r) {
                $cells = [$r['id'], ...($e['number'] ? [$r['number']] : []), ...($e['workflow'] ? [$r['state']] : [])];
                foreach ($names as $n) {
                    $v = $r['values']->$n;
                    $cells[] = $e['fields'][$n]['type'] === 'reference' ? ($r['labels']->$n ?? '') : (is_bool($v) ? ($v ? 'true' : 'false') : $v);
                }
                $out .= Csv::line($cells);
            }
        }
        DB::table('sys_audit')->insert(['at' => Definition::now(), 'username' => $this->person->username, 'entity' => $entity, 'action' => 'export', 'changes' => '{}']);
        return $out;
    }

    /** All rows or none. A reference is given by its id or by its title. @return array<string, mixed> */
    public function import(string $entity, string $csv, bool $try): array
    {
        $this->access->require(Definition::entity($entity)['access']['create']);
        $rows = Csv::read($csv);
        $names = array_shift($rows) ?? [];
        $fields = Definition::entity($entity)['fields'];
        if (!$rows || count($rows) > 5000 || array_diff($names, array_keys($fields))) {
            throw new ApiError(422, 'import', 'The first line must have the names of fields, and 1 to 5000 lines must follow.');
        }
        $errors = [];
        try {
            Definition::transaction(function () use ($rows, $names, $entity, $fields, $try, &$errors): void {
                foreach ($rows as $i => $cells) {
                    if (count($cells) !== count($names)) {
                        $errors[] = ['line' => $i + 2, 'message' => 'The number of cells differs from the first line.', 'fields' => (object) []];
                        continue;
                    }
                    $input = array_combine($names, $cells);
                    foreach ($input as $n => $v) {
                        if ($fields[$n]['type'] === 'reference' && $v !== '' && !ctype_digit($v)) {
                            $input[$n] = $this->byTitle($fields[$n]['to'], $v);
                        }
                    }
                    try {
                        Definition::transaction(fn () => $this->insert($entity, $input));
                    } catch (ApiError $e) {
                        $errors[] = ['line' => $i + 2, 'message' => $e->getMessage(), 'fields' => (object) $e->fields];
                    }
                    if (count($errors) >= 100) {
                        break;
                    }
                }
                if ($errors || $try) {
                    throw new \DomainException();
                }
            });
        } catch (\DomainException) {
            return ['imported' => 0, 'lines' => count($rows), 'errors' => $errors];
        }
        return ['imported' => count($rows), 'lines' => count($rows), 'errors' => []];
    }

    private function byTitle(string $entity, string $title): int
    {
        $found = $this->visible($entity)->where(Definition::entity($entity)['title'][0], $title)->limit(2)->pluck('id');
        return $found->count() === 1 ? (int) $found[0] : 0;
    }

    // --- attached files -----------------------------------------------------------------------------------------------------
    /** @return list<array<string, mixed>> */
    public function files(string $entity, int $id): array
    {
        $this->row($entity, $id);
        return DB::table('sys_files')->where('entity', $entity)->where('record_id', $id)->orderBy('name')->orderByDesc('version')->get()
            ->map(fn ($f) => ['id' => (int) $f->id, 'name' => $f->name, 'version' => (int) $f->version, 'bytes' => (int) $f->bytes, 'sha256' => $f->sha256,
                'username' => $f->username, 'at' => str_replace(' ', 'T', $f->at)])->all();
    }

    /** A file with the same name becomes the next version; the earlier ones stay. @return list<array<string, mixed>> */
    public function attach(string $entity, int $id, string $name, string $content): array
    {
        return $this->guarded(function () use ($entity, $id, $name, $content): array {
            $this->row($entity, $id, 'update', true);
            if (!Definition::entity($entity)['attachments']) {
                throw ApiError::notFound();
            }
            Files::check($name, $content);
            $hash = Files::keep($content);
            $version = 1 + (int) DB::table('sys_files')->where(['entity' => $entity, 'record_id' => $id, 'name' => $name])->max('version');
            DB::table('sys_files')->insert(['entity' => $entity, 'record_id' => $id, 'name' => $name, 'version' => $version, 'bytes' => strlen($content),
                'sha256' => $hash, 'username' => $this->person->username, 'at' => Definition::now()]);
            $this->audited($entity, $id, 'attach', ['file' => [null, "$name ($version)"]]);
            return $this->files($entity, $id);
        });
    }

    /** @return array{string, string} */
    public function file(string $entity, int $id, int $file): array
    {
        $this->row($entity, $id);
        $f = DB::table('sys_files')->where(['id' => $file, 'entity' => $entity, 'record_id' => $id])->first() ?? throw ApiError::notFound();
        return [$f->name, Files::read($f->sha256)];
    }
}
