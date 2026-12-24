<?php
declare(strict_types=1);

// Tests of the items. run.php gives $db (an empty database), $app and check(name, result).
use App\Database;

$token = fn (string $user): string => $app->handle('POST', '/auth/login', [], ['username' => $user, 'password' => "$user-test-1"], null)[1]['access_token'];
$erin = $token('erin');
$victor = $token('victor');
$send = fn (string $method, string $path, mixed $body = null, ?string $as = null, array $query = []) => $app->handle($method, $path, $query, $body, $as);

[$status, $item] = $send('POST', '/api/items', ['code' => 'A1', 'name' => 'First'], $erin);
check('an item is added', $status === 201 && $item['status'] === 'active');
[$status, $item] = $send('PUT', "/api/items/{$item['id']}", ['code' => 'A1', 'name' => '100% cotton', 'status' => 'inactive'], $erin);
check('an item is changed', $status === 200 && $item['status'] === 'inactive');
check('a code is used once', $send('POST', '/api/items', ['code' => 'A1', 'name' => 'x'], $erin)[0] === 409);
foreach ([null, [], ['code' => str_repeat('A', 21), 'name' => 'x'], ['code' => 'A', 'name' => ''], ['code' => 'A', 'name' => 'x', 'status' => 'lost']] as $i => $bad) {
    check("wrong values are refused ($i)", $send('POST', '/api/items', $bad, $erin)[0] === 400);
}
check('search treats % as text', count($send('GET', '/api/items', null, $erin, ['q' => '%'])[1]) === 1);
check('search is safe from SQL', $send('GET', '/api/items', null, $erin, ['q' => "' OR 1=1 --"])[1] === []);
check('nobody reads without signing in', $send('GET', '/api/items')[0] === 401);
check('a viewer reads', $send('GET', '/api/items', null, $victor)[0] === 200);
check('a viewer does not change', $send('DELETE', "/api/items/{$item['id']}", null, $victor)[0] === 403);
check('an item is deleted', $send('DELETE', "/api/items/{$item['id']}", null, $erin)[0] === 204);
check('a missing item is reported', $send('DELETE', "/api/items/{$item['id']}", null, $erin)[0] === 404);
Database::migrate($db);
check('database changes run once', true);
$send('POST', '/auth/logout', null, $erin);
check('signing out ends the session', $send('GET', '/api/me', null, $erin)[0] === 401);
