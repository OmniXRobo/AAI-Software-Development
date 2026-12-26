<?php

declare(strict_types=1);

namespace App\Core;

/** What the user interface needs, with only the parts this person may use. */
final class Meta
{
    /** @return array<string, mixed> */
    public static function for(Person $person): array
    {
        $all = Definition::all();
        $access = new Access($person);
        $entities = [];
        foreach ($all['entities'] as $name => $e) {
            if (!$person->has($e['access']['read'])) {
                continue;
            }
            $fields = [];
            foreach ($e['fields'] as $n => $f) {
                if ($access->readable($f)) {
                    $fields[$n] = array_diff_key($f, ['read_roles' => 1, 'write_roles' => 1, 'compute' => 1, 'rollup' => 1, 'given' => 1, 'unique' => 1, 'choices' => 1, 'sort' => 1, 'descending' => 1])
                        + ['writable' => $access->writable($f)];
                    $fields[$n]['filter_by'] = (object) $f['filter_by'];
                }
            }
            $may = [];
            foreach ($e['access'] as $op => $roles) {
                $may[$op] = $person->has($roles);
            }
            $see = fn (array $names): array => array_values(array_filter($names, fn ($n) => isset($fields[$n])));
            $screen = $e['screen'];
            $screen['columns'] = $see($screen['columns']);
            $screen['sections'] = array_values(array_filter(array_map(fn ($s) => ['fields' => $see($s['fields'])] + $s, $screen['sections']), fn ($s) => $s['fields'] !== []));
            $flow = $e['workflow'];
            $entities[$name] = array_intersect_key($e, array_flip(['label', 'label_ar', 'plural', 'plural_ar', 'number', 'attachments', 'children']))
                + ['title' => $see($e['title']), 'fields' => (object) $fields, 'can' => $may, 'screen' => $screen, 'workflow' => $flow ? ['states' => $flow['states'],
                    'transitions' => array_map(fn ($t) => array_intersect_key($t, ['label' => 1, 'label_ar' => 1, 'comment' => 1, 'approvals' => 1]), $flow['transitions'])] : null];
        }
        $modules = array_map(fn ($m) => ['entities' => array_values(array_filter($m['entities'], fn ($n) => isset($entities[$n])))] + $m, $all['modules']);
        $reports = array_filter($all['reports'], fn ($r) => $person->has($r['roles']) && isset($entities[$r['entity']]));
        return ['name' => $all['name'], 'name_ar' => $all['name_ar'], 'languages' => $all['languages'], 'currency' => $all['currency'], 'timezone' => $all['timezone'],
            'person' => ['id' => $person->id, 'username' => $person->username, 'name' => $person->name, 'admin' => $person->admin, 'must_change' => $person->mustChange,
                'org' => $person->org, 'roles' => $person->roles],
            'roles' => $person->admin ? array_map(fn ($r) => ['label' => $r['label'], 'label_ar' => $r['label_ar']], $all['roles']) : (object) [],
            'modules' => array_values(array_filter($modules, fn ($m) => $m['entities'] !== [])), 'entities' => (object) $entities,
            'reports' => (object) array_map(fn ($r) => array_diff_key($r, ['where' => 1, 'roles' => 1]), $reports)];
    }
}
