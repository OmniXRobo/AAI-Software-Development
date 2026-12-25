<?php

declare(strict_types=1);

namespace App\Core;

use Illuminate\Support\Facades\DB;

/** Sign-in, sessions and passwords. The database keeps only a hash of each token and password. */
final class Auth
{
    private const ROUNDS = 210000;
    private const HOURS = 10;

    public static function hash(string $password): string
    {
        $salt = bin2hex(random_bytes(16));
        return 'pbkdf2$' . self::ROUNDS . "\$$salt\$" . hash_pbkdf2('sha512', $password, $salt, self::ROUNDS, 128);
    }

    public static function fits(string $password, string $stored): bool
    {
        [, $rounds, $salt, $hash] = explode('$', $stored) + ['', '1', '', ''];
        return hash_equals($hash, hash_pbkdf2('sha512', $password, $salt, (int) $rounds, 128));
    }

    public static function good(string $password, string $username): void
    {
        if (mb_strlen($password) < 12 || mb_strlen($password) > 200 || str_contains(mb_strtolower($password), mb_strtolower($username))) {
            throw new ApiError(422, 'password', 'A password has at least 12 characters and does not contain the user name.', ['password' => 'invalid']);
        }
    }

    /** @return array{string, Person} the token and who it belongs to */
    public static function signIn(string $username, string $password): array
    {
        $now = Definition::now();
        $u = DB::table('sys_users')->where('username', mb_strtolower(trim($username)))->first();
        $locked = $u && $u->locked_until !== null && $u->locked_until > $now;
        // The same work for an unknown name, so the time of the answer does not tell which names exist.
        $fits = self::fits($password, $u->password ?? 'pbkdf2$' . self::ROUNDS . '$0$0');
        if (!$u || !$u->active || $locked || !$fits) {
            if ($u && !$locked) {
                DB::table('sys_users')->where('id', $u->id)->increment('failures');
                DB::table('sys_users')->where('id', $u->id)->where('failures', '>=', 5)->update(['failures' => 0, 'locked_until' => gmdate('Y-m-d H:i:s', time() + 900)]);
            }
            DB::table('sys_audit')->insert(['at' => $now, 'username' => mb_substr($username, 0, 60), 'entity' => 'sys_users', 'action' => 'sign_in_failed', 'changes' => '{}']);
            throw new ApiError(401, 'sign_in', 'User name or password is wrong, or the account is locked for some minutes.');
        }
        DB::table('sys_users')->where('id', $u->id)->update(['failures' => 0, 'locked_until' => null]);
        $token = bin2hex(random_bytes(32));
        DB::table('sys_sessions')->insert(['token' => hash('sha256', $token), 'member' => $u->id, 'expires' => gmdate('Y-m-d H:i:s', time() + self::HOURS * 3600)]);
        DB::table('sys_audit')->insert(['at' => $now, 'username' => $u->username, 'entity' => 'sys_users', 'action' => 'sign_in', 'changes' => '{}']);
        return [$token, Person::load((int) $u->id) ?? throw ApiError::forbidden()];
    }

    public static function person(string $token): ?Person
    {
        $id = $token === '' ? null : DB::table('sys_sessions')->where('token', hash('sha256', $token))->where('expires', '>', Definition::now())->value('member');
        return $id === null ? null : Person::load((int) $id);
    }

    public static function signOut(string $token): void
    {
        DB::table('sys_sessions')->where('token', hash('sha256', $token))->delete();
    }

    public static function change(Person $person, string $old, string $new, string $token): void
    {
        if (!self::fits($old, DB::table('sys_users')->where('id', $person->id)->value('password'))) {
            throw new ApiError(422, 'password', 'The present password is wrong.', ['old' => 'invalid']);
        }
        self::good($new, $person->username);
        DB::table('sys_users')->where('id', $person->id)->update(['password' => self::hash($new), 'must_change' => false]);
        DB::table('sys_sessions')->where('member', $person->id)->where('token', '<>', hash('sha256', $token))->delete();
    }

    /** The first account, only in an empty database. Its password comes from APP_ADMIN_PASSWORD or is written to a file once. */
    public static function first(): ?string
    {
        if (DB::table('sys_users')->exists()) {
            return null;
        }
        $given = (string) env('APP_ADMIN_PASSWORD', '');
        $password = $given !== '' ? $given : bin2hex(random_bytes(10));
        self::good($password, 'admin');
        DB::table('sys_users')->insert(['username' => 'admin', 'name' => 'Administrator', 'password' => self::hash($password), 'active' => true, 'admin' => true,
            'must_change' => $given === '']);
        if ($given !== '') {
            return 'The account admin has the password from APP_ADMIN_PASSWORD.';
        }
        $file = storage_path('first-password.txt');
        file_put_contents($file, "$password\n");
        chmod($file, 0600);
        return "The first password of admin is in $file. Change it at the first sign-in and delete the file.";
    }
}
