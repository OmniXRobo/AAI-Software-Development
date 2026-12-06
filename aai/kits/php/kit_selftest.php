<?php
// Self-test of the PHP kit, run by AAI's test suite (tests/test_kits.py).
require __DIR__ . '/AaiSecurity/autoload.php';
use AaiSecurity\{Users, Sessions, Policy, Audit, AccessDenied, Passwords};
$fail = 0;
function ok(bool $c, string $m) { global $fail; echo ($c ? "PASS " : "FAIL ") . $m . "\n"; if (!$c) $fail++; }
$db = new PDO('sqlite::memory:');
$users = new Users($db); $sessions = new Sessions($db, 2); $audit = new Audit($db);
$policy = new Policy(['admin' => ['*'], 'requester' => ['trip.create', 'trip.view'], 'approver' => ['trip.view', 'trip.approve']]);
$users->create('alice', 'alice-pass-1', 'requester', 'depot-1');
$users->create('bob', 'bob-pass-12', 'approver', 'depot-1');
ok(Passwords::verify('x-long-pass', Passwords::hash('x-long-pass')), 'hash verifies');
ok(!str_contains(Passwords::hash('x-long-pass'), 'x-long-pass'), 'hash hides the password');
try { Passwords::hash('short'); ok(false, 'short password refused'); } catch (InvalidArgumentException $e) { ok(true, 'short password refused'); }
ok($users->authenticate('alice', 'alice-pass-1') !== null, 'login with right password');
ok($users->authenticate('alice', 'wrong-pass') === null, 'login with wrong password refused');
ok($users->authenticate('nobody', 'x') === null, 'unknown user refused');
$a = $users->authenticate('alice', 'alice-pass-1'); $t = $sessions->create($a);
ok($sessions->get($t)?->username === 'alice', 'session resolves');
ok(!str_contains($t, 'alice'), 'token not derived from username');
ok($sessions->get('forged-token') === null, 'forged token refused');
$sessions->revoke($t); ok($sessions->get($t) === null, 'logout revokes');
$b = $users->authenticate('bob', 'bob-pass-12');
ok($policy->allowed($b, 'trip.approve') && !$policy->allowed($a, 'trip.approve'), 'role permissions');
try { $policy->require(null, 'trip.view'); ok(false, 'anonymous 401'); } catch (AccessDenied $e) { ok($e->getCode() === 401, 'anonymous 401'); }
try { $policy->require($a, 'trip.approve'); ok(false, 'forbidden 403'); } catch (AccessDenied $e) { ok($e->getCode() === 403, 'forbidden 403'); }
try { $policy->checkNotCreator($b, 'bob', 'approve'); ok(false, 'separation of duties'); } catch (AccessDenied $e) { ok(true, 'separation of duties'); }
try { $policy->checkOwner($b, 'alice'); ok(false, 'record owner'); } catch (AccessDenied $e) { ok(true, 'record owner'); }
$policy->checkGroup($b, 'depot-1'); ok(true, 'same group allowed');
$audit->log('bob', 'trip.approve', 'trip:1'); $audit->log('alice', 'trip.create', 'trip:2');
ok($audit->verify(), 'audit chain verifies');
$db->exec("UPDATE aai_audit SET actor = 'mallory' WHERE id = 1"); ok(!$audit->verify(), 'audit tamper detected');
exit($fail ? 1 : 0);
